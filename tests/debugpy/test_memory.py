# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import base64

import pytest

from debugpy.common.messaging import InvalidMessageError
from tests import debug
from tests.debug import runners


def test_bytes_memory_producers_and_boundaries(pyfile, target, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        payload = b"A\0CDE"
        empty = b""
        mutable = bytearray(b"abc")
        page = b"x" * 65536

        class Derived(bytes):
            pass

        derived = Derived(b"abc")
        print("first")  # @first
        assert payload == b"new"
        print("second")  # @second
        assert empty == b"" and mutable == b"abc" and page and derived

    with debug.Session() as session:
        session.capabilities["supportsMemoryReferences"] = True
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["first", "second"])
        stop = session.wait_for_stop("breakpoint")
        assert session.initialize_response["supportsReadMemoryRequest"] is True

        def evaluate(expression):
            return session.request(
                "evaluate", {"frameId": stop.frame_id, "expression": expression}
            )

        def read(reference, offset=0, count=4096):
            return session.request(
                "readMemory",
                {"memoryReference": reference, "offset": offset, "count": count},
            )

        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        locals_ref = scopes[0]["variablesReference"]
        variables = {
            entry["name"]: entry
            for entry in session.request(
                "variables", {"variablesReference": locals_ref}
            )["variables"]
        }
        reference = variables["payload"]["memoryReference"]
        assert evaluate("payload")["memoryReference"] == reference
        for value in ("mutable", "derived"):
            assert "memoryReference" not in variables[value]
            assert "memoryReference" not in evaluate(value)
        assert "memoryReference" not in session.request(
            "evaluate", {"expression": "b'frame-less'"}
        )

        for offset, count, expected, unreadable in (
            (0, 4096, b"A\0CDE", 4091),
            (1, 2, b"\0C", 0),
            (5, 4, b"", 4),
            (99, 4, b"", 4),
            (0, 0, b"", 0),
            (-2, 5, b"", 2),
        ):
            result = read(reference, offset, count)
            assert base64.b64decode(result["data"]) == expected
            assert result.get("unreadableBytes", 0) == unreadable
        assert read(variables["empty"]["memoryReference"], count=2)["unreadableBytes"] == 2
        assert len(base64.b64decode(
            read(variables["page"]["memoryReference"], count=65536)["data"]
        )) == 65536
        for count in (-1, True, 1.0, 65537):
            with pytest.raises(InvalidMessageError):
                read(reference, count=count)
        for offset in (True, 1.0, 2**53, -(2**53)):
            with pytest.raises(InvalidMessageError):
                read(reference, offset=offset)
        with pytest.raises(InvalidMessageError):
            read("0x10000", count=0)

        assigned = session.request(
            "setVariable",
            {"variablesReference": locals_ref, "name": "payload", "value": "b'assigned'"},
        )
        assert base64.b64decode(read(assigned["memoryReference"])["data"]) == b"assigned"
        expression = session.request(
            "setExpression",
            {"frameId": stop.frame_id, "expression": "payload", "value": "b'new'"},
        )
        assert base64.b64decode(read(expression["memoryReference"])["data"]) == b"new"
        # Old references denote captured bytes, not the current variable binding.
        assert base64.b64decode(read(reference)["data"]) == b"A\0CDE"
        session.request_continue()
        session.wait_for_stop("breakpoint")
        with pytest.raises(InvalidMessageError):
            read(reference, count=0)
        session.request_continue()


@pytest.mark.parametrize("client_support", [None, False])
def test_client_without_memory_references(
    pyfile, target, run, tracing_backend, client_support
):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        value = b"payload"
        print(value)  # @bp

    with debug.Session() as session:
        if client_support is not None:
            session.capabilities["supportsMemoryReferences"] = client_support
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["bp"])
        stop = session.wait_for_stop("breakpoint")
        result = session.request(
            "evaluate", {"frameId": stop.frame_id, "expression": "value"}
        )
        assert result["result"] == "b'payload'"
        assert "memoryReference" not in result
        session.request_continue()


@pytest.mark.parametrize("run", runners.all_attach_connect)
def test_reattach_does_not_revive_memory_reference(pyfile, target, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import time
        import debuggee
        import debugpy
        from debuggee import scratchpad

        debuggee.setup()
        payload = b"captured"
        debugpy.breakpoint()
        object()  # @first
        scratchpad["exit"] = False
        while not scratchpad["exit"]:
            time.sleep(0.01)
            debugpy.breakpoint()
            object()  # @second
        assert payload == b"captured"

    with debug.Session() as first:
        first.capabilities["supportsMemoryReferences"] = True
        first.captured_output = set()
        first.expected_exit_code = None
        with run(first, target(code_to_debug)):
            expected_sockets = first.expected_adapter_sockets.copy()
            exit_code_unavailable = first.exit_code_unavailable
        stop = first.wait_for_stop("breakpoint")
        reference = first.request(
            "evaluate", {"frameId": stop.frame_id, "expression": "payload"}
        )["memoryReference"]
        first.disconnect()

    with debug.Session() as second:
        second.capabilities["supportsMemoryReferences"] = True
        second.exit_code_unavailable = exit_code_unavailable
        second.config.update(first.config)
        second.expected_adapter_sockets = expected_sockets
        if "connect" in second.config:
            connect = second.config["connect"]
            second.connect_to_adapter((connect["host"], connect["port"]))
        with second.request_attach():
            pass
        stop = second.wait_for_stop("breakpoint")
        with pytest.raises(InvalidMessageError):
            second.request("readMemory", {"memoryReference": reference, "count": 0})
        new_reference = second.request(
            "evaluate", {"frameId": stop.frame_id, "expression": "payload"}
        )["memoryReference"]
        assert new_reference != reference
        response = second.request(
            "readMemory", {"memoryReference": new_reference, "count": 32}
        )
        assert base64.b64decode(response["data"]) == b"captured"
        assert response["unreadableBytes"] == 24
        second.scratchpad["exit"] = True
        second.request_continue()
    first.wait_for_exit()
