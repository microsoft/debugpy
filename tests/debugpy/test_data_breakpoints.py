# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

# Multiple assignments on one line are intentional.
# ruff: noqa: E702

import sys
import sysconfig

import pytest

from debugpy.common.messaging import InvalidMessageError
from tests import debug
from tests.debug import runners, targets
from tests.patterns import some


_FREE_THREADED = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
_SUPPORTED = sys.version_info[:2] in (
    {(3, 14), (3, 15)} if _FREE_THREADED else {(3, 12), (3, 13), (3, 14), (3, 15)}
)


@pytest.fixture
def watch_backend(tracing_backend, monkeypatch):
    if not _SUPPORTED or tracing_backend != "monitoring":
        pytest.skip("Requires data breakpoint support")
    if _FREE_THREADED:
        monkeypatch.setenv("PYTHON_GIL", "0")


def _info(session, name, **scope):
    return session.request("dataBreakpointInfo", {"name": name, **scope})


def _set(session, *entries):
    return session.request("setDataBreakpoints", {"breakpoints": list(entries)})["breakpoints"]


def _evaluate(session, stop, expression):
    return session.request(
        "evaluate", {"frameId": stop.frame_id, "expression": expression}
    )["result"]


def _stop(session, program, line, reason="breakpoint"):
    return session.wait_for_stop(reason, expected_frames=[some.dap.frame(program, line)])


def _expired(session, bp):
    body = session.wait_for_next_event("breakpoint")
    assert body["reason"] == "changed"
    assert body["breakpoint"] == some.dict.containing({
        "id": bp["id"], "verified": False, "message": some.str,
    })


def test_watch_binding_across_resumes_and_replacements(pyfile, watch_backend):
    @pyfile
    def code_to_debug():
        import sys

        def work():
            value = []
            alias = value
            unused = 0
            print("ready")  # @arm
            alias.append(1)
            value = alias; value = [2]  # @stores
            print(value)  # @reenable
            value, paired = [3], True  # @paired
            unused = 1
            assert value == [3] and paired and unused == 1

        work()
        print(sys.version_info[:2])  # @finished

    with debug.Session() as session:
        with runners.launch["internalConsole"](session, targets.Program(code_to_debug)):
            (capabilities,) = session.all_events("capabilities")
            assert capabilities["capabilities"]["supportsDataBreakpoints"] is True
            assert session.initialize_response["supportsDataBreakpoints"] is False
            session.set_breakpoints(code_to_debug, ["arm", "reenable", "finished"])
        stop = _stop(session, code_to_debug, "arm")
        if _FREE_THREADED:
            assert _evaluate(session, stop, "sys._is_gil_enabled()") == "False"
        local_scope, global_scope = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        info = _info(session, "value", variablesReference=local_scope["variablesReference"])
        data_id = info["dataId"]
        assert data_id and info["accessTypes"] == ["write"] and info["canPersist"] is False
        assert _info(session, "value", frameId=stop.frame_id)["dataId"] == data_id
        for args in (
            {"name": "value[0]", "frameId": stop.frame_id},
            {"name": "value", "variablesReference": global_scope["variablesReference"]},
            {"name": "value", "asAddress": True, "frameId": stop.frame_id},
        ):
            unsupported = _info(session, **args)
            assert unsupported["dataId"] is None and unsupported["description"]
        unused = _info(session, "unused", frameId=stop.frame_id)["dataId"]
        assert unused and unused != data_id

        entry = {"dataId": data_id}
        bp, read, unknown = _set(
            session, entry, {"dataId": unused, "accessType": "read"}, {"dataId": "unknown"},
        )
        assert bp["verified"]
        assert not read["verified"] and "write" in read["message"]
        assert not unknown["verified"] and "expired" in unknown["message"]
        with pytest.raises(InvalidMessageError):
            _set(session, entry, {})

        session.request_continue()
        stop = _stop(session, code_to_debug, "stores", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert _evaluate(session, stop, "value is alias and value == [1]") == "True"
        repeated, stale = _set(session, entry, {"dataId": unused})
        assert repeated == bp and not stale["verified"] and "expired" in stale["message"]

        session.request_continue()
        stop = _stop(session, code_to_debug, "stores", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert _evaluate(session, stop, "value is alias and value == [1]") == "True"
        assert not _set(session)
        mask = "sys.monitoring.get_local_events(sys.monitoring.DEBUGGER_ID, work.__code__)"
        assert _evaluate(session, stop, f"bool({mask} & sys.monitoring.events.INSTRUCTION)") == "False"

        session.request_continue()
        stop = _stop(session, code_to_debug, "reenable")
        (reenabled,) = _set(session, entry)
        assert reenabled["verified"] and reenabled["id"] != bp["id"]
        session.request_continue()
        stop = _stop(session, code_to_debug, "paired", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [reenabled["id"]]
        assert _evaluate(session, stop, "value") == "[2]"
        session.request_continue()
        _expired(session, reenabled)
        stop = _stop(session, code_to_debug, "finished")
        (expired,) = _set(session, entry)
        assert not expired["verified"] and "expired" in expired["message"]
        assert _evaluate(
            session, stop, f"bool({mask} & (sys.monitoring.events.INSTRUCTION | sys.monitoring.events.PY_RETURN))"
        ) == "False"
        session.request_continue()


def test_watch_armed_at_pending_store(pyfile, watch_backend):
    @pyfile
    def code_to_debug():
        def work():
            value = 1
            value = 2  # @store
            assert value == 2

        work()

    lines = code_to_debug.read_text(encoding="utf-8").splitlines()
    line = code_to_debug.lines["store"]
    column = lines[line - 1].index("value") + 1
    with debug.Session() as session:
        with runners.launch["internalConsole"](session, targets.Program(code_to_debug)):
            (column_bp,) = session.request("setBreakpoints", {
                "source": {"path": str(code_to_debug)},
                "breakpoints": [{"line": line, "column": column}],
            })["breakpoints"]
            assert column_bp["verified"]
        stop = _stop(session, code_to_debug, "store")
        assert stop.frames[0]["column"] == column
        data_id = _info(session, "value", frameId=stop.frame_id)["dataId"]
        (bp,) = _set(session, {"dataId": data_id})
        assert bp["verified"]
        session.request_continue()
        stop = _stop(session, code_to_debug, "store", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert _evaluate(session, stop, "value") == "1"
        session.request_continue()
        _expired(session, bp)


def test_watch_conditions_and_unwind(pyfile, watch_backend):
    @pyfile
    def code_to_debug():
        def work():
            closed = 0
            inner = lambda: closed
            shadowed = 0
            value = 1
            print(value)  # @arm
            value = 2
            value = 2  # @hit
            value = 3
            value = 4
            print(value, inner(), shadowed, [shadowed for shadowed in range(2)])
            raise ValueError

        try:
            work()
        except ValueError:
            print("caught")  # @caught

    with debug.Session() as session:
        with runners.launch["internalConsole"](session, targets.Program(code_to_debug)):
            session.request("setExceptionBreakpoints", {"filters": []})
            session.set_breakpoints(code_to_debug, ["arm", "caught"])
        stop = _stop(session, code_to_debug, "arm")
        for name in ("closed", "shadowed"):
            assert _info(session, name, frameId=stop.frame_id)["dataId"] is None
        data_id = _info(session, "value", frameId=stop.frame_id)["dataId"]
        for fields in ({"condition": "("}, {"hitCondition": "%0"}):
            (invalid,) = _set(session, {"dataId": data_id, **fields})
            assert not invalid["verified"] and "condition" in invalid["message"]
        entry = {"dataId": data_id, "condition": "value == 2", "hitCondition": "%2"}
        (bp,) = _set(session, entry)
        assert bp["verified"]
        session.request_continue()
        stop = _stop(session, code_to_debug, "hit", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert _evaluate(session, stop, "value") == "2"
        assert _set(session, entry) == [bp]
        session.request_continue()
        _expired(session, bp)
        _stop(session, code_to_debug, "caught")
        (expired,) = _set(session, entry)
        assert not expired["verified"]
        session.request_continue()


def test_replacement_and_clear_while_condition_is_in_flight(pyfile, watch_backend):
    @pyfile
    def code_to_debug():
        import threading

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        proceed = threading.Event()
        peer_done = threading.Event()

        def predicate(label, is_owner, value):
            backchannel.send([label, is_owner, value])
            assert backchannel.receive() == label
            return True

        def work(is_owner):
            value = 1
            if is_owner:
                proceed.set()  # @arm
                assert peer_done.wait(20)
            else:
                assert proceed.wait(20)
            value = 2; value = 3
            if not is_owner:
                peer_done.set()
            return value

        peer = threading.Thread(target=work, args=(False,))
        peer.start()
        assert work(True) == 3
        peer.join(20)
        assert not peer.is_alive()
        print("done")  # @finished

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with runners.launch["internalConsole"](session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["arm", "finished"])
        stop = _stop(session, code_to_debug, "arm")
        data_id = _info(session, "value", frameId=stop.frame_id)["dataId"]

        def install(label):
            (bp,) = _set(session, {"dataId": data_id, "condition": f"predicate({label!r}, is_owner, value)"})
            assert bp["verified"]
            return bp

        original = install("old")
        session.request_continue()
        assert backchannel.receive() == ["old", True, 1]
        replacement = install("new")
        assert replacement["id"] != original["id"]
        backchannel.send("old")
        assert backchannel.receive() == ["new", True, 2]
        assert not _set(session)
        backchannel.send("new")
        _stop(session, code_to_debug, "finished")
        session.request_continue()


def test_disconnect_clears_live_watch(pyfile, watch_backend):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()

        def work():
            value = 1
            value = 2  # @arm
            monitoring = sys.monitoring
            mask = monitoring.get_local_events(monitoring.DEBUGGER_ID, work.__code__)
            backchannel.send(mask)
            assert value == 2

        work()

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with runners.attach_connect["cli"](session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["arm"])
        stop = _stop(session, code_to_debug, "arm")
        data_id = _info(session, "value", frameId=stop.frame_id)["dataId"]
        (bp,) = _set(session, {"dataId": data_id})
        assert bp["verified"]
        session.request("disconnect", {"terminateDebuggee": False}, freeze=False)
        assert backchannel.receive() == 0


def test_unsupported_backend_does_not_offer_data_breakpoints(pyfile, tracing_backend):
    if _SUPPORTED and tracing_backend == "monitoring":
        pytest.skip("This backend supports data breakpoints")

    @pyfile
    def code_to_debug():
        def work():
            value = 0
            value = 1  # @arm
            assert value == 1

        work()

    with debug.Session() as session:
        with runners.launch["internalConsole"](session, targets.Program(code_to_debug)):
            assert session.initialize_response["supportsDataBreakpoints"] is False
            assert not session.all_events("capabilities")
            session.set_breakpoints(code_to_debug, ["arm"])
        stop = _stop(session, code_to_debug, "arm")
        info = _info(session, "value", frameId=stop.frame_id)
        assert info["dataId"] is None and "sys.monitoring" in info["description"]
        (bp,) = _set(session, {"dataId": "other-session"})
        assert not bp["verified"] and "sys.monitoring" in bp["message"]
        session.request_continue()


def test_watch_module_global_across_functions_and_module_scope(pyfile, watch_backend):
    @pyfile
    def code_to_debug():
        import sys

        global_value = 1
        shadowed_value = 10
        container = {"global_value": 1}

        def pre_called_writer():
            global global_value
            global_value += 1  # @pre_called_store

        def shadowing_fn():
            global_value = 99
            return global_value

        def update():
            global global_value
            local_value = 10
            shadowed_value = 20
            print(local_value, shadowed_value, container)  # @arm
            local_value = 30
            global_value = 2  # @fn_store
            assert local_value == 30

        pre_called_writer()
        assert global_value == 2
        update()
        assert shadowing_fn() == 99

        class Holder:
            global_value = 123

        assert Holder.global_value == 123
        exec("global_value = 3", globals(), {"global_value": 0})
        assert global_value == 2
        exec("global_value = 4", globals())  # @exec_store
        assert global_value == 4
        pre_called_writer()
        assert global_value == 5
        print("after_clear")  # @clear_point
        global_value = 6
        print("reenable")  # @reenable
        global_value = 7  # @module_store
        assert global_value == 7 and shadowed_value == 10 and sys.version_info[:2]

    with debug.Session() as session:
        with runners.launch["internalConsole"](session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["arm", "clear_point", "reenable"])
        stop = _stop(session, code_to_debug, "arm")
        local_scope, global_scope = session.request(
            "scopes", {"frameId": stop.frame_id}
        )["scopes"]
        # Global-scope discovery succeeds with explicit global description.
        info = _info(
            session,
            "global_value",
            variablesReference=global_scope["variablesReference"],
        )
        data_id = info["dataId"]
        assert (
            data_id
            and "global" in info["description"]
            and info["accessTypes"] == ["write"]
            and info["canPersist"] is False
        )
        # frameId-only falls back to globals when not shadowed by a local.
        assert (
            _info(session, "global_value", frameId=stop.frame_id)["dataId"] == data_id
        )
        # Locals scope rejects a global-only name.
        assert (
            _info(
                session,
                "global_value",
                variablesReference=local_scope["variablesReference"],
            )["dataId"]
            is None
        )
        # frameId-only respects local shadowing, while Globals scope selects the global.
        shadow_auto = _info(session, "shadowed_value", frameId=stop.frame_id)
        shadow_global = _info(
            session,
            "shadowed_value",
            variablesReference=global_scope["variablesReference"],
        )
        assert shadow_auto["dataId"] and shadow_global["dataId"]
        assert shadow_auto["dataId"] != shadow_global["dataId"]
        assert "local" in shadow_auto["description"]
        assert "global" in shadow_global["description"]
        # Nonexistent global and non-scope variablesReference are rejected.
        assert (
            _info(
                session,
                "does_not_exist",
                variablesReference=global_scope["variablesReference"],
            )["dataId"]
            is None
        )
        global_vars = session.request(
            "variables", {"variablesReference": global_scope["variablesReference"]}
        )["variables"]
        container_ref = next(
            v["variablesReference"] for v in global_vars if v["name"] == "container"
        )
        assert (
            _info(session, "global_value", variablesReference=container_ref)["dataId"]
            is None
        )

        # Install the global watch and verify read-access is rejected.
        entry = {"dataId": data_id}
        bp, read_bp = _set(session, entry, {"dataId": data_id, "accessType": "read"})
        assert bp["verified"]
        assert not read_bp["verified"] and "write" in read_bp["message"]

        # 1) Stops on STORE_GLOBAL inside update(), skipping local_value = 30.
        session.request_continue()
        stop = _stop(session, code_to_debug, "fn_store", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert _evaluate(session, stop, "global_value") == "2"

        # 2) Returning from update(), shadowing_fn(), class Holder, and
        # exec(..., custom_locals) must NOT expire or trigger the watch.
        # exec("global_value = 4", globals()) triggers before writing 4.
        session.request_continue()
        stop = session.wait_for_stop("data breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert _evaluate(session, stop, "global_value") == "2"

        # 3) Previously DISABLEd pre_called_writer() triggers on STORE_GLOBAL.
        session.request_continue()
        stop = _stop(session, code_to_debug, "pre_called_store", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert _evaluate(session, stop, "global_value") == "4"

        # 4) Clear the watch at clear_point and verify instrumentation is dropped.
        session.request_continue()
        stop = _stop(session, code_to_debug, "clear_point")
        assert not _set(session)
        assert (
            _evaluate(
                session,
                stop,
                "bool(sys.monitoring.get_local_events("
                "sys.monitoring.DEBUGGER_ID, pre_called_writer.__code__) "
                "& sys.monitoring.events.INSTRUCTION)",
            )
            == "False"
        )
        assert (
            _evaluate(
                session,
                stop,
                "bool(sys.monitoring.get_events(sys.monitoring.DEBUGGER_ID) "
                "& sys.monitoring.events.INSTRUCTION)",
            )
            == "False"
        )

        # 5) Re-enable at module top level (verify module Locals == Globals == data_id)
        # and verify module-scope STORE_NAME triggers.
        session.request_continue()
        stop = _stop(session, code_to_debug, "reenable")
        mod_local, mod_global = session.request("scopes", {"frameId": stop.frame_id})[
            "scopes"
        ]
        assert (
            _info(
                session,
                "global_value",
                variablesReference=mod_local["variablesReference"],
            )["dataId"]
            == data_id
        )
        assert (
            _info(
                session,
                "global_value",
                variablesReference=mod_global["variablesReference"],
            )["dataId"]
            == data_id
        )
        assert (
            _info(session, "global_value", frameId=stop.frame_id)["dataId"] == data_id
        )
        (reenabled,) = _set(session, entry)
        assert reenabled["verified"] and reenabled["id"] != bp["id"]

        session.request_continue()
        stop = _stop(session, code_to_debug, "module_store", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [reenabled["id"]]
        assert _evaluate(session, stop, "global_value") == "6"
        session.request_continue()


def test_watch_module_global_isolation_threads_and_generators(pyfile, watch_backend):
    @pyfile
    def other_module():
        shared = 100

        def write_other():
            global shared
            shared = 200

        assert shared == 100

    @pyfile
    def code_to_debug():
        import importlib.util
        import sys
        import threading

        spec = importlib.util.spec_from_file_location("other_module", sys.argv[1])
        other = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(other)

        shared = 0
        worker_ready = threading.Event()
        go_write = threading.Event()

        def suspended_gen():
            global shared
            gen_local = 1
            yield gen_local  # @gen_arm
            shared = 1  # @gen_store
            yield shared

        def discoverer():
            print("discover_in_thread")  # @thread_arm

        def waiting_writer():
            global shared
            worker_ready.set()
            assert go_write.wait(20)
            shared = 2  # @worker_store

        gen = suspended_gen()
        assert next(gen) == 1
        worker = threading.Thread(target=waiting_writer)
        worker.start()
        assert worker_ready.wait(20)

        t = threading.Thread(target=discoverer)
        t.start()
        t.join(20)
        assert not t.is_alive()

        # Writing same-named global in another module must not trigger.
        other.write_other()
        assert other.shared == 200 and shared == 0

        # Resuming suspended generator triggers via PY_RESUME.
        assert next(gen) == 1
        # Already-running worker thread triggers after discoverer thread exited.
        go_write.set()
        worker.join(20)
        assert not worker.is_alive() and shared == 2 and sys.version_info[:2]

    with debug.Session() as session:
        with runners.launch["internalConsole"](
            session, targets.Program(code_to_debug, args=[str(other_module)])
        ):
            session.set_breakpoints(code_to_debug, ["gen_arm", "thread_arm"])
        # Verify Globals scope works from a generator frame while Locals scope rejects it.
        stop = _stop(session, code_to_debug, "gen_arm")
        gen_local_scope, gen_global_scope = session.request(
            "scopes", {"frameId": stop.frame_id}
        )["scopes"]
        assert (
            _info(
                session,
                "gen_local",
                variablesReference=gen_local_scope["variablesReference"],
            )["dataId"]
            is None
        )
        gen_global_id = _info(
            session, "shared", variablesReference=gen_global_scope["variablesReference"]
        )["dataId"]
        assert gen_global_id

        # Continue to discoverer thread, arm watch there, then let discoverer exit.
        session.request_continue()
        stop = _stop(session, code_to_debug, "thread_arm")
        _, thread_global_scope = session.request("scopes", {"frameId": stop.frame_id})[
            "scopes"
        ]
        thread_global_id = _info(
            session,
            "shared",
            variablesReference=thread_global_scope["variablesReference"],
        )["dataId"]
        assert thread_global_id
        (bp,) = _set(session, {"dataId": thread_global_id})
        assert bp["verified"]

        # Resumed generator stops at gen_store (other_module.write_other skipped).
        session.request_continue()
        stop = _stop(session, code_to_debug, "gen_store", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert _evaluate(session, stop, "shared") == "0"

        # Already-running worker thread stops at worker_store.
        session.request_continue()
        stop = _stop(session, code_to_debug, "worker_store", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert _evaluate(session, stop, "shared") == "1"
        session.request_continue()


def test_watch_module_global_conditions_pending_store_and_disconnect(
    pyfile, watch_backend
):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        value = 1

        def work():
            global value
            value = 1  # @arm
            value = 1  # @hit_same
            # fmt: off
            value = 2; value = 3  # @stores
            # fmt: on
            value = 4  # @disconnect_point
            monitoring = sys.monitoring
            backchannel.send(
                [
                    monitoring.get_local_events(monitoring.DEBUGGER_ID, work.__code__),
                    monitoring.get_events(monitoring.DEBUGGER_ID),
                ]
            )
            assert value == 4

        work()
        assert value == 4

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with runners.attach_connect["cli"](session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["arm", "disconnect_point"])
        # Stopped on line `value = 1` before STORE_GLOBAL executes.
        stop = _stop(session, code_to_debug, "arm")
        _, global_scope = session.request("scopes", {"frameId": stop.frame_id})[
            "scopes"
        ]
        data_id = _info(
            session, "value", variablesReference=global_scope["variablesReference"]
        )["dataId"]
        assert data_id
        # Hit 1 is pending `value = 1` on @arm, Hit 2 is `value = 1` on @hit_same,
        # Hit 3 is `value = 2`, Hit 4 is `value = 3` (where old value == 2).
        (bp,) = _set(
            session,
            {"dataId": data_id, "condition": "value == 1", "hitCondition": "%2"},
        )
        assert bp["verified"]
        session.request_continue()
        stop = _stop(session, code_to_debug, "hit_same", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert _evaluate(session, stop, "value") == "1"

        # Switch to unconditional watch and verify both same-line stores stop.
        (uncond,) = _set(session, {"dataId": data_id})
        assert uncond["verified"]
        session.request_continue()
        stop = _stop(session, code_to_debug, "stores", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [uncond["id"]]
        assert _evaluate(session, stop, "value") == "1"

        session.request_continue()
        stop = _stop(session, code_to_debug, "stores", "data breakpoint")
        assert stop.body["hitBreakpointIds"] == [uncond["id"]]
        assert _evaluate(session, stop, "value") == "2"

        session.request_continue()
        _stop(session, code_to_debug, "disconnect_point")
        session.request("disconnect", {"terminateDebuggee": False}, freeze=False)
        assert backchannel.receive() == [0, 0]
