# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from collections import defaultdict
import sys
import sysconfig
import threading
from types import SimpleNamespace

import pytest

from tests import debug, timeline
from tests.debug import runners, targets
from tests.patterns import some


def test_breakpoints_in_threads_started_before_listen(pyfile, tracing_backend):
    @pyfile
    def code_to_debug():
        import queue
        import sys
        import threading

        import debuggee
        import debugpy
        from debuggee import backchannel

        debuggee.setup()
        queues = [queue.Queue() for _ in range(10)]
        ready = [threading.Event() for _ in queues]
        threads = []
        change_frame = object()
        frame_changed = queue.Queue()

        def worker(index):
            ready[index].set()
            while True:
                value = queues[index].get()
                if value is None:
                    return
                if value is change_frame:
                    frame_changed.put(None)
                    continue
                observed = value  # @bp
                backchannel.send(["ran", index, observed])

        def start(index):
            thread = threading.Thread(
                target=worker, args=(index,), name=f"worker-{index}"
            )
            threads.append(thread)
            thread.start()
            assert ready[index].wait(20)

        for index in range(5):
            start(index)
        legacy_cpython = sys.implementation.name == "cpython" and not hasattr(
            threading, "settrace_all_threads"
        )
        original_setswitchinterval = sys.setswitchinterval
        original_interval = sys.getswitchinterval()
        frame_changes = []

        def setswitchinterval(interval):
            if interval > original_interval:
                # Force a real worker frame change before the scheduling guard
                # takes effect, rather than relying on a particular timeslice.
                ident = threads[0].ident
                assert ident is not None
                previous = sys._current_frames()[ident]
                queues[0].put(change_frame)
                frame_changed.get(timeout=10)
                assert sys._current_frames()[ident] is not previous
                frame_changes.append(True)
            original_setswitchinterval(interval)

        if legacy_cpython:
            sys.setswitchinterval = setswitchinterval
        try:
            debugpy.listen((sys.argv[1], int(sys.argv[2])))
            for index in range(5, 10):
                start(index)
            backchannel.send("ready")
            for _ in queues:
                index = backchannel.receive()
                queues[index].put(index)
        finally:
            sys.setswitchinterval = original_setswitchinterval
        assert not legacy_cpython or frame_changes
        assert backchannel.receive() == "finish"
        for work_queue in queues:
            work_queue.put(None)
        for thread in threads:
            thread.join()

    with debug.Session() as session:
        session.exit_code_unavailable = "API attach does not own the entry point."
        session.config.update(
            {"connect": {"host": "127.0.0.1", "port": 0}, "subProcess": False}
        )
        session.spawn_debuggee.env["DEBUGPY_USE_SETTRACE"] = (
            "1" if tracing_backend == "settrace" else "0"
        )
        backchannel = session.open_backchannel()
        session.spawn_debuggee([code_to_debug, "127.0.0.1", 0])
        host, port = session.wait_for_adapter_socket()
        session.config["connect"] = {"host": host, "port": port}
        assert backchannel.receive() == "ready"
        session.expect_server_socket()
        session.connect_to_adapter((host, port))
        with session.request_attach():
            (bp,) = session.set_breakpoints(code_to_debug, ["bp"])
            assert bp["verified"]

        for index in range(10):
            marker = f"worker-ran-{index}"
            messages = []

            def receive_marker():
                messages.append(backchannel.receive())
                session.timeline.mark(marker, block=False)

            reader = threading.Thread(target=receive_marker, daemon=True)
            reader.start()
            backchannel.send(index)
            first = session.timeline.wait_for_next(
                timeline.Event("stopped") | timeline.Mark(marker),
                freeze=False,
                observe=False,
            )
            assert first != timeline.Mark(marker), (
                f"worker-{index} ran without stopping: {messages}"
            )
            stop = session.wait_for_stop(
                "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "bp")]
            )
            assert stop.body["hitBreakpointIds"] == [bp["id"]]
            assert session.request(
                "evaluate", {"expression": "index", "frameId": stop.frame_id}
            )["result"] == str(index)
            session.request_continue()
            reader.join(timeout=10)
            assert not reader.is_alive()
            assert messages == [["ran", index, index]]

        backchannel.send("finish")
        session.wait_for_exit()


@pytest.mark.parametrize("backend", ["monitoring", "settrace"])
def test_caller_activation_preserves_breakpoint_filter(monkeypatch, backend):
    from debugpy.server import tracing
    from debugpy.server.tracing import Breakpoint, Source, breakpoints, pycompat

    state = type(tracing.tracer)()
    state._started = True
    # Exercise exact per-code filtering without the free-threaded fallback.
    monkeypatch.setattr(pycompat, "is_gil_enabled", lambda: True)
    if backend == "monitoring":
        if sys.version_info < (3, 12):
            pytest.skip("Requires sys.monitoring")
        from sys import monitoring
        from debugpy.server.tracing.monitoring_engine import MonitoringEngine

        engine = MonitoringEngine(state)
        monkeypatch.setattr(monitoring, "get_events", lambda tool_id: 0)
        monkeypatch.setattr(monitoring, "set_events", lambda tool_id, mask: None)
        monkeypatch.setattr(monitoring, "restart_events", lambda: None)
    else:
        from debugpy.server.tracing.settrace_engine import SettraceEngine

        engine = SettraceEngine(state)

    def selected():
        return 1

    def unrelated():
        return 2

    code = selected.__code__
    caller = SimpleNamespace(f_code=code, f_back=None)
    current = SimpleNamespace(
        f_code=unrelated.__code__, f_back=caller, f_trace=None, f_globals={}
    )
    monkeypatch.setattr(Breakpoint, "_all", {})
    monkeypatch.setattr(Breakpoint, "_at", defaultdict(lambda: defaultdict(list)))
    monkeypatch.setattr(breakpoints, "_on_breakpoints_changed", lambda: None)
    Breakpoint(1, Source(code.co_filename), code.co_firstlineno + 1)
    enabled = []
    monkeypatch.setattr(engine, "enable_code_tracing", enabled.append)
    monkeypatch.setattr(
        engine, "enable_frame_tracing", lambda frame: enabled.append(frame.f_code)
    )
    monkeypatch.setattr(
        sys, "_current_frames", lambda: pytest.fail("must use the supplied caller chain")
    )

    engine.enable_breakpointed_code_tracing(current)

    assert enabled == [code]


@pytest.mark.skipif(sys.version_info < (3, 12), reason="Requires sys.monitoring")
@pytest.mark.parametrize(
    "run",
    [
        pytest.param(runners.attach_connect["api"], id="listen-wait"),
        pytest.param(runners.attach_listen["api"], id="connect-wait"),
    ],
)
def test_existing_module_after_generator_return(pyfile, run):
    @pyfile
    def startup_probe():
        import sys
        import threading
        from types import SimpleNamespace

        import debugpy
        from debuggee import backchannel
        from debugpy.common import messaging
        from debugpy.server.tracing import Breakpoint, Thread
        from debugpy.server.tracing.monitoring_engine import MonitoringEngine
        from debugpy.server.tracing.tracer import tracer

        gil_enabled = getattr(sys, "_is_gil_enabled", lambda: True)()
        target = sys.modules["__main__"].__file__
        frame = sys._getframe()
        while frame.f_code.co_filename != target:
            frame = frame.f_back
        module_code = frame.f_code
        del frame

        main_ident = threading.main_thread().ident
        scan_ready = threading.Event()
        in_write = threading.Event()
        release_write = threading.Event()
        sent = threading.Event()
        wait_for_client = debugpy.wait_for_client
        current_frames = sys._current_frames
        write_json = messaging.JsonIOStream.write_json
        send_thread_event = Thread._send_thread_event
        scan = MonitoringEngine.enable_breakpointed_code_tracing
        arm_active = MonitoringEngine._arm_active_breakpoints
        discover = MonitoringEngine._snapshot_live_discovery
        state = {"startup_events": None, "captured": False}

        def wait_and_announce():
            # Idle startup no longer announces MainThread via a LINE callback.
            assert scan_ready.wait(20), "startup never began its frame scan"
            Thread.from_python_thread(None)
            wait_for_client()

        def hold_write(stream, message):
            if (
                threading.get_ident() == main_ident
                and message.get("event") == "thread"
                and message.get("body", {}).get("reason") == "started"
                and not in_write.is_set()
            ):
                in_write.set()
                assert release_write.wait(20), "startup never captured MainThread"
            return write_json(stream, message)

        def observe_thread_event(channel, body):
            result = send_thread_event(channel, body)
            if threading.get_ident() == main_ident and in_write.is_set():
                sent.set()
            return result

        def capture_then_release():
            if sys._getframe(1).f_code is not arm_active.__code__:
                return current_frames()
            assert gil_enabled, "attach startup scanned other threads without the GIL"
            if state["captured"]:
                return current_frames()
            state["captured"] = True
            scan_ready.set()
            assert in_write.wait(20), "MainThread never announced itself"
            frames = current_frames()
            frame = frames[main_ident]
            generator_seen = False
            module_seen = False
            capturing = True
            stack = []
            while frame is not None:
                is_send = (
                    frame.f_code.co_name == "_send_message"
                    and frame.f_globals.get("__name__") == messaging.__name__
                )
                generator_seen |= is_send
                if capturing:
                    stack.append(frame.f_code)
                if is_send:
                    capturing = False
                module_seen |= frame.f_code is module_code
                frame = frame.f_back
            assert generator_seen and module_seen
            release_write.set()
            assert sent.wait(20), "thread-start send did not return"
            # Preserve the real code chain but model its captured f_back chain
            # ending at the generator after it returns.
            captured = None
            for code in reversed(stack):
                captured = SimpleNamespace(f_code=code, f_back=captured)
            frames[main_ident] = captured
            return frames

        def sample_startup():
            assert state["captured"] is gil_enabled
            state["startup_events"] = sys.monitoring.get_local_events(
                sys.monitoring.DEBUGGER_ID, module_code
            )
            assert state["startup_events"] == 0, "startup did not miss the module"
            if not gil_enabled:
                assert (
                    sys.monitoring.get_events(sys.monitoring.DEBUGGER_ID)
                    & sys.monitoring.events.LINE
                )

        def observe_scan(engine, frame=None):
            result = scan(engine, frame)
            if tracer._started and frame is None and state["startup_events"] is None:
                sample_startup()
            return result

        def miss_in_discovery(engine, *, discover_bp, check_paths, data_names):
            sample_startup()
            # Simulate unavailable discovery, retaining the legacy fallback.
            bp_result, data_result = discover(
                engine,
                discover_bp=discover_bp,
                check_paths=check_paths,
                data_names=data_names,
            )
            if bp_result is not None:
                bp_result = bp_result._replace(codes=[], complete=False)
            return bp_result, data_result

        def report():
            assert debugpy.is_client_connected()
            assert type(tracer._engine) is MonitoringEngine
            backchannel.send(
                {
                    "startup_events": state["startup_events"],
                    "caller_events": sys.monitoring.get_local_events(
                        sys.monitoring.DEBUGGER_ID, module_code
                    ),
                    "line_event": sys.monitoring.events.LINE,
                    "breakpoints": [
                        [bp.line, bp.verified, bp.is_enabled, bp.hit_count]
                        for bp in Breakpoint._all.values()
                    ],
                }
            )

        if gil_enabled:
            debugpy.wait_for_client = wait_and_announce
            messaging.JsonIOStream.write_json = hold_write
            Thread._send_thread_event = staticmethod(observe_thread_event)
        if gil_enabled or not tracer._engine._live_code_supported:
            MonitoringEngine.enable_breakpointed_code_tracing = observe_scan
        else:
            MonitoringEngine._snapshot_live_discovery = miss_in_discovery
        sys._current_frames = capture_then_release

    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        print("done")  # @bp

    with debug.Session() as session:
        session.spawn_debuggee.env["DEBUGPY_USE_SETTRACE"] = "0"
        backchannel = session.open_backchannel()
        spawn_debuggee = session.spawn_debuggee

        def spawn_with_probe(*args, setup, **kwargs):
            setup = (
                f"_probe = __import__('runpy').run_path({startup_probe.strpath!r})\n"
                + setup
                + "\n_probe['report']()\n"
            )
            return spawn_debuggee(*args, setup=setup, **kwargs)

        spawn_with_probe.env = spawn_debuggee.env
        session.spawn_debuggee = spawn_with_probe
        with run(session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["bp"])

        observed = backchannel.receive()
        assert observed["startup_events"] == 0
        assert observed["breakpoints"] == [[code_to_debug.lines["bp"], True, True, 0]]
        first = session.timeline.wait_for_next(
            timeline.Event("stopped") | timeline.Event("terminated"),
            freeze=False,
            observe=False,
        )
        assert first.event == "stopped", "existing module breakpoint was missed"
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )
        assert observed["caller_events"] & observed["line_event"]
        session.request_continue()
        session.wait_for_exit()
        assert len(session.all_events("stopped")) == 1
        assert session.captured_stdout("utf-8").replace("\r\n", "\n") == "done\n"


@pytest.mark.skipif(
    not sysconfig.get_config_var("Py_GIL_DISABLED")
    or sys.version_info[:2] not in {(3, 14), (3, 15)}
    or sys.version_info[:3] < (3, 14, 8)
    or sys.platform not in {"win32", "linux", "darwin"}
    or sys.flags.gil == 1,
    reason="Requires supported free-threaded CPython",
)
def test_monitoring_late_attach_to_frozen_active_loop(pyfile):
    @pyfile
    def code_to_debug():
        import gc
        import sys
        import threading
        from sys import monitoring

        import debuggee
        import debugpy
        from debuggee import backchannel

        ready, release = threading.Event(), threading.Event()

        def worker():
            for i in range(2):
                if i == 0:
                    ready.set()
                    assert release.wait(30)
                value = i  # @loop
                assert value == i

        debuggee.setup()
        assert not sys._is_gil_enabled()
        thread = threading.Thread(target=worker, name="Already in loop")
        thread.start()
        try:
            assert ready.wait(30)
            assert monitoring.get_tool(monitoring.DEBUGGER_ID) is None
            gc.freeze()
            assert not any(obj is worker.__code__ for obj in gc.get_objects())
            debugpy.listen((sys.argv[1], int(sys.argv[2])))
            backchannel.send("in-loop")
            assert backchannel.receive() == "run"
            backchannel.send(
                [
                    not sys._is_gil_enabled(),
                    bool(
                        monitoring.get_local_events(
                            monitoring.DEBUGGER_ID, worker.__code__
                        )
                        & monitoring.events.LINE
                    ),
                ]
            )
            release.set()
        finally:
            release.set()
            thread.join()
            gc.unfreeze()

    with debug.Session() as session:
        host, port = runners.attach_connect.host, runners.attach_connect.port
        session.exit_code_unavailable = (
            "API attach does not own the Python entry point."
        )
        session.config.update(
            {"connect": {"host": host, "port": port}, "subProcess": False}
        )
        session.spawn_debuggee.env["DEBUGPY_USE_SETTRACE"] = "0"
        backchannel = session.open_backchannel()
        session.spawn_debuggee([code_to_debug, host, port])
        host, port = session.wait_for_adapter_socket()
        session.config["connect"] = {"host": host, "port": port}
        assert backchannel.receive() == "in-loop"
        session.expect_server_socket()
        session.connect_to_adapter((host, port))
        with session.request_attach():
            (bp,) = session.set_breakpoints(code_to_debug, ["loop"])
            assert bp["verified"]

        backchannel.send("run")
        assert backchannel.receive() == [True, True]
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "loop")]
        )
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert (
            session.request("evaluate", {"expression": "i", "frameId": stop.frame_id})[
                "result"
            ]
            == "0"
        )
        session.set_breakpoints(code_to_debug, [])
        session.request_continue()
        session.wait_for_exit()
