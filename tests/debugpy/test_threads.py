# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest
import sys
import sysconfig
import time

from tests import debug
from tests import timeline
from tests.debug import runners, targets
from tests.patterns import some


# On a free-threaded (no-GIL) build, the debugger cannot safely walk a thread's
# live frame stack while that thread is still running (it races the thread's own
# pushes/pops of frames). The "resume_one" scenario below deliberately requests
# the stack of a thread that is still running, which is only safe under the GIL.
_FREE_THREADED = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
_TRACING_BACKENDS = (
    ["monitoring", "settrace"] if sys.version_info >= (3, 12) else ["settrace"]
)


@pytest.mark.parametrize("backend", _TRACING_BACKENDS)
@pytest.mark.parametrize("reason", ["breakpoint", "function breakpoint", "exception"])
def test_stop_all_threads_on_suspend_false(pyfile, target, run, backend, reason):
    @pyfile
    def code_to_debug():
        import debuggee
        import queue
        import sys
        import threading
        from debuggee import backchannel

        debuggee.setup()
        commands = queue.Queue()
        ready = threading.Event()

        def worker():
            ready.set()
            while True:
                message = commands.get()
                if message == "finish":
                    return
                backchannel.send(message)

        def trigger():
            value = 42  # @breakpoint
            try:
                if sys.argv[1] == "exception":
                    raise ValueError("local stop")
            except ValueError:
                pass
            return value

        thread = threading.Thread(target=worker)
        thread.start()
        ready.wait()
        trigger()
        commands.put("finish")
        thread.join()

    with debug.Session() as session:
        session.config["stopAllThreadsOnSuspend"] = False
        session.config["steppingResumesAllThreads"] = False
        session.config.env["DEBUGPY_USE_SETTRACE"] = (
            "1" if backend == "settrace" else "0"
        )
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug, args=[reason])):
            if reason == "breakpoint":
                session.set_breakpoints(code_to_debug, ["breakpoint"])
            elif reason == "function breakpoint":
                session.request(
                    "setFunctionBreakpoints", {"breakpoints": [{"name": "trigger"}]}
                )
            else:
                session.request("setExceptionBreakpoints", {"filters": ["raised"]})

        stop = session.wait_for_stop(reason, all_threads_stopped=False)
        session.request(
            "evaluate",
            {"frameId": stop.frame_id, "expression": "commands.put('after-stop')"},
        )
        assert backchannel.receive() == "after-stop"
        session.request("next", {"threadId": stop.thread_id}, freeze=False)
        session.wait_for_next_event("continued", freeze=False)
        stepped = session.wait_for_stop("step", all_threads_stopped=False)
        session.request(
            "evaluate",
            {"frameId": stepped.frame_id, "expression": "commands.put('after-step')"},
        )
        assert backchannel.receive() == "after-step"
        response = session.request(
            "continue", {"threadId": 999999999, "singleThread": False}, freeze=False
        )
        assert response["allThreadsContinued"] is True


@pytest.mark.parametrize("backend", _TRACING_BACKENDS)
def test_legacy_step_completion_restores_all_stop(pyfile, target, run, backend):
    @pyfile
    def code_to_debug():
        import debuggee
        import threading

        debuggee.setup()
        ready = threading.Event()
        finish = threading.Event()

        def worker():
            ready.set()
            while not finish.is_set():
                finish.wait(0.01)

        thread = threading.Thread(target=worker, name="stepping-worker")
        thread.start()
        ready.wait()
        print("ready")  # @main
        finish.set()
        thread.join()

    with debug.Session() as session:
        session.config["steppingResumesAllThreads"] = False
        session.config.env["DEBUGPY_USE_SETTRACE"] = (
            "1" if backend == "settrace" else "0"
        )
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["main"])

        stop = session.wait_for_stop("breakpoint")
        worker_id = next(
            thread["id"] for thread in session.request("threads")["threads"]
            if thread["name"] == "stepping-worker"
        )
        # A global stop can arrive while the worker is still in a native wait.
        response = session.request(
            "continue", {"threadId": worker_id, "singleThread": True}, freeze=False
        )
        assert response["allThreadsContinued"] is False
        session.wait_for_next_event(
            "continued", some.dict.containing({"allThreadsContinued": False}),
            freeze=False,
        )
        session.request("next", {"threadId": stop.thread_id}, freeze=False)
        session.wait_for_next_event("continued", freeze=False)
        stepped = session.wait_for_stop("step")
        assert stepped.thread_id == stop.thread_id
        session.request_continue()


@pytest.mark.parametrize("backend", _TRACING_BACKENDS)
def test_independent_single_thread_continues(pyfile, target, run, backend):
    @pyfile
    def code_to_debug():
        import debuggee
        import threading
        from debuggee import backchannel

        debuggee.setup()
        release = threading.Event()
        finish = threading.Event()
        ready = [threading.Event(), threading.Event()]
        progress = [False, False]

        def worker(index):
            ready[index].set()
            while not release.is_set():
                release.wait(0.01)
            progress[index] = True
            backchannel.send(index)
            while not finish.is_set():
                finish.wait(0.01)
            backchannel.send(index)

        workers = [
            threading.Thread(target=worker, args=(i,), name=f"worker-{i}")
            for i in range(2)
        ]
        for thread in workers:
            thread.start()
        for event in ready:
            event.wait()
        print("ready")  # @main
        for thread in workers:
            thread.join()

    with debug.Session() as session:
        session.config.setdefault("env", {})["DEBUGPY_USE_SETTRACE"] = (
            "1" if backend == "settrace" else "0"
        )
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["main"])

        stop = session.wait_for_stop("breakpoint")
        workers = {
            thread["name"]: thread["id"]
            for thread in session.request("threads")["threads"]
        }
        session.request(
            "evaluate", {"frameId": stop.frame_id, "expression": "release.set()"}
        )
        for index in range(2):
            thread_id = workers[f"worker-{index}"]
            response = session.request(
                "continue",
                {"threadId": thread_id, "singleThread": True},
                freeze=False,
            )
            assert response["allThreadsContinued"] is False
            session.wait_for_next_event(
                "continued",
                some.dict.containing(
                    {"threadId": thread_id, "allThreadsContinued": False}
                ),
                freeze=False,
            )
            assert backchannel.receive() == index
            result = session.request(
                "evaluate", {"frameId": stop.frame_id, "expression": "progress"}
            )
            assert result["result"] == (
                "[True, False]" if index == 0 else "[True, True]"
            )

        # Both independently resumed threads must remain runnable.
        session.request(
            "evaluate",
            {"frameId": stop.frame_id, "expression": "finish.set()"},
            freeze=False,
        )
        assert {backchannel.receive(), backchannel.receive()} == {0, 1}
        session.request_continue()


@pytest.mark.parametrize("backend", _TRACING_BACKENDS)
@pytest.mark.parametrize("command", ["next", "stepIn", "stepOut"])
@pytest.mark.parametrize("granularity", ["line", "instruction"])
def test_single_thread_steps_preserve_other_threads(
    pyfile, target, run, backend, command, granularity
):
    @pyfile
    def code_to_debug():
        import debuggee
        import threading
        from debuggee import backchannel

        debuggee.setup()
        ready = threading.Event()
        finish = threading.Event()
        progress = False  # noqa: F841

        def worker():
            global progress
            ready.set()
            while not finish.is_set():
                finish.wait(0.01)
            progress = True
            backchannel.send("finished")

        def callee():
            return 42

        def helper():
            value = callee()  # @step
            return value

        thread = threading.Thread(target=worker)
        thread.start()
        ready.wait()
        helper()
        thread.join()

    with debug.Session() as session:
        session.config.setdefault("env", {})["DEBUGPY_USE_SETTRACE"] = (
            "1" if backend == "settrace" else "0"
        )
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["step"])

        stop = session.wait_for_stop("breakpoint")
        session.request(
            "evaluate", {"frameId": stop.frame_id, "expression": "finish.set()"}
        )
        session.request(
            command,
            {
                "threadId": stop.thread_id,
                "granularity": granularity,
                "singleThread": True,
            },
            freeze=False,
        )
        continued = session.wait_for_next_event(
            "continued",
            some.dict.containing({"threadId": stop.thread_id}),
            freeze=False,
        )
        assert continued["allThreadsContinued"] is False
        stepped = session.wait_for_stop("step")
        assert stepped.thread_id == stop.thread_id
        result = session.request(
            "evaluate", {"frameId": stepped.frame_id, "expression": "progress"}
        )
        assert result["result"] == "False"
        session.request_continue()
        assert backchannel.receive() == "finished"


@pytest.mark.parametrize("backend", _TRACING_BACKENDS)
@pytest.mark.parametrize("first_action", ["next", "continue"])
def test_single_thread_step_with_unregistered_peer(
    pyfile, target, run, backend, first_action
):
    @pyfile
    def code_to_debug():
        import debuggee
        import threading
        import time
        from debuggee import backchannel

        debuggee.setup()
        ready = threading.Event()
        finish = threading.Event()
        progress = False  # noqa: F841

        def worker():
            global progress
            ready.set()
            finish.wait()
            progress = True
            backchannel.send("finished")

        def helper():
            finish.set()  # @step
            time.sleep(0.05)  # @after_wake
            return progress  # @check

        thread = threading.Thread(target=worker)
        thread.start()
        ready.wait()
        helper()
        thread.join()
        done = True  # @alone
        assert done

    with debug.Session() as session:
        session.config.setdefault("env", {})["DEBUGPY_USE_SETTRACE"] = (
            "1" if backend == "settrace" else "0"
        )
        backchannel = session.open_backchannel()
        breakpoints = (
            ["step", "alone"]
            if first_action == "next"
            else ["step", "check", "alone"]
        )
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, breakpoints)

        stop = session.wait_for_stop("breakpoint")
        if first_action == "next":
            session.request(
                "next",
                {"threadId": stop.thread_id, "singleThread": True},
                freeze=False,
            )
            continued = session.wait_for_next_event(
                "continued",
                some.dict.containing({"threadId": stop.thread_id}),
                freeze=False,
            )
            assert continued["allThreadsContinued"] is False
            after_wake = session.wait_for_stop("step")
            assert after_wake.thread_id == stop.thread_id

            session.request(
                "next",
                {"threadId": after_wake.thread_id, "singleThread": True},
                freeze=False,
            )
            continued = session.wait_for_next_event(
                "continued",
                some.dict.containing({"threadId": after_wake.thread_id}),
                freeze=False,
            )
            assert continued["allThreadsContinued"] is False
            checked = session.wait_for_stop("step")
        else:
            response = session.request(
                "continue",
                {"threadId": stop.thread_id, "singleThread": True},
                freeze=False,
            )
            assert response["allThreadsContinued"] is False
            continued = session.wait_for_next_event(
                "continued",
                some.dict.containing({"threadId": stop.thread_id}),
                freeze=False,
            )
            assert continued["allThreadsContinued"] is False
            checked = session.wait_for_stop("breakpoint")

        assert checked.thread_id == stop.thread_id
        result = session.request(
            "evaluate", {"frameId": checked.frame_id, "expression": "progress"}
        )
        assert result["result"] == "False"

        session.request_continue()
        assert backchannel.receive() == "finished"

        alone = session.wait_for_stop("breakpoint")
        assert len(session.request("threads")["threads"]) == 1
        session.request(
            "next",
            {"threadId": alone.thread_id, "singleThread": True},
            freeze=False,
        )
        continued = session.wait_for_next_event(
            "continued",
            some.dict.containing({"threadId": alone.thread_id}),
            freeze=False,
        )
        assert continued["allThreadsContinued"] is True
        session.wait_for_stop("step", all_threads_stopped=False)
        session.request_continue()


@pytest.mark.parametrize("backend", _TRACING_BACKENDS)
@pytest.mark.parametrize(
    "stop_all, stale_target",
    [
        pytest.param(False, True, id="local-policy-stale-target"),
        pytest.param(True, False, id="global-policy-live-target"),
    ],
)
def test_pause_stops_all_threads(pyfile, target, run, backend, stop_all, stale_target):
    @pyfile
    def code_to_debug():
        import debuggee
        import threading
        from debuggee import backchannel

        debuggee.setup()
        finish = threading.Event()

        def worker(name):
            backchannel.send(name)
            while not finish.wait(0.01):
                pass

        workers = [
            threading.Thread(target=worker, args=(name,), name=name)
            for name in ("pause-worker-0", "pause-worker-1")
        ]
        for thread in workers:
            thread.start()
        for thread in workers:
            thread.join()

    with debug.Session() as session:
        session.config["stopAllThreadsOnSuspend"] = stop_all
        session.config.env["DEBUGPY_USE_SETTRACE"] = (
            "1" if backend == "settrace" else "0"
        )
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            pass
        assert {backchannel.receive(), backchannel.receive()} == {
            "pause-worker-0", "pause-worker-1"
        }
        thread_id = next(
            thread["id"]
            for thread in session.request("threads")["threads"]
            if thread["name"] == "pause-worker-0"
        )
        session.request(
            "pause", {"threadId": 999999999 if stale_target else thread_id},
            freeze=False,
        )
        stopped = session.wait_for_stop("pause")
        session.request(
            "evaluate", {"frameId": stopped.frame_id, "expression": "finish.set()"}
        )
        session.request_continue()


@pytest.mark.parametrize("backend", _TRACING_BACKENDS)
def test_local_stop_and_partial_step(pyfile, target, run, backend):
    @pyfile
    def code_to_debug():
        import debuggee
        import threading
        from debuggee import backchannel, scratchpad

        debuggee.setup()
        scratchpad["finish"] = False
        scratchpad["advance"] = False

        def worker():
            backchannel.send("ready")
            while not scratchpad["finish"]:  # @worker
                threading.Event().wait(0.01)

        def peer():
            while not scratchpad["advance"]:
                threading.Event().wait(0.01)
            backchannel.send("advanced")

        thread = threading.Thread(target=worker, name="step-target")
        other = threading.Thread(target=peer)
        thread.start()
        other.start()
        thread.join()
        other.join()

    with debug.Session() as session:
        session.config["stopAllThreadsOnSuspend"] = False
        session.config.setdefault("env", {})["DEBUGPY_USE_SETTRACE"] = (
            "1" if backend == "settrace" else "0"
        )
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["worker"])
        assert backchannel.receive() == "ready"
        stopped = session.wait_for_stop("breakpoint", all_threads_stopped=False)
        thread_id = stopped.thread_id
        session.set_breakpoints(code_to_debug, [])
        session.request(
            "next", {"threadId": thread_id, "singleThread": True}, freeze=False
        )
        continued = session.wait_for_next_event(
            "continued",
            some.dict.containing({"threadId": thread_id}),
            freeze=False,
        )
        assert continued["allThreadsContinued"] is True
        stepped = session.wait_for_stop("step", all_threads_stopped=False)
        assert stepped.thread_id == thread_id
        session.scratchpad["advance"] = True
        assert backchannel.receive() == "advanced"
        session.scratchpad["finish"] = True
        response = session.request(
            "continue", {"threadId": thread_id, "singleThread": True}, freeze=False
        )
        assert response["allThreadsContinued"] is True


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_concurrent_breakpoint_single_stop(pyfile, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import threading
        import time
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        gate = threading.Barrier(2, timeout=30)

        def second_worker():
            gate.wait()
            arrived = True  # @second
            assert arrived

        worker = threading.Thread(target=second_worker, name="second-worker")
        worker.start()
        # Once counted, the worker stays in stdlib code until the gate opens.
        deadline = time.monotonic() + 30
        while gate.n_waiting != 1:
            assert time.monotonic() < deadline, "Worker did not enter the barrier"
            time.sleep(0.01)
        backchannel.send("ready")
        assert backchannel.receive() == "stop"
        first = True  # @first
        assert first
        worker.join(30)
        assert not worker.is_alive()
        backchannel.send("done")

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["first", "second"])
        assert backchannel.receive() == "ready"
        backchannel.send("stop")
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="first")]
        )
        threads = session.request("threads")["threads"]
        second_id = next(t["id"] for t in threads if t["name"] == "second-worker")
        assert second_id != stop.thread_id
        assert session.request(
            "evaluate",
            {"frameId": stop.frame_id, "expression": "gate.wait()"},
        )["result"] in ("0", "1")

        deadline = time.monotonic() + 30
        while True:
            response = session.send_request(
                "stackTrace", {"threadId": second_id, "levels": 1}
            ).wait_for_response(raise_if_failed=False)
            if response.success:
                frames = response.body["stackFrames"]
                if frames and frames[0] == some.dap.frame(code_to_debug, line="second"):
                    break
            else:
                # No-GIL threads reject snapshots until suspension captures a frame.
                assert "not suspended" in str(response.body)
            assert time.monotonic() < deadline, "Second thread did not reach its stop"

        assert len(session.all_occurrences_of(timeline.Event("stopped"))) == 1
        session.set_breakpoints(code_to_debug, [])
        session.request_continue()
        assert backchannel.receive() == "done"
    assert len(session.all_occurrences_of(timeline.Event("stopped"))) == 1


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_cross_thread_is_alive_identity(pyfile, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import threading
        import debuggee

        debuggee.setup()
        release = threading.Event()
        queried = threading.Thread(target=release.wait, name="queried-thread")
        queried.start()
        polling = threading.Thread(name="polling-thread")
        # Enter is_alive directly, without a user wrapper registering the caller first.
        polling.run = queried.is_alive
        polling.start()
        polling.join(30)
        assert not polling.is_alive()
        release.set()
        queried.join(30)
        assert not queried.is_alive()

    with debug.Session() as session:
        session.config["justMyCode"] = False
        with run(session, targets.Program(code_to_debug)):
            session.request(
                "setFunctionBreakpoints",
                {"breakpoints": [
                    {"name": "is_alive", "condition": "self.name == 'queried-thread'"}
                ]},
            )
        stop = session.wait_for_stop("function breakpoint")
        assert stop.frames[0]["name"] == "is_alive"
        threads = {t["id"]: t["name"] for t in session.request("threads")["threads"]}
        assert threads[stop.thread_id] == "polling-thread"
        assert "queried-thread" in threads.values()
        assert session.request(
            "evaluate", {"frameId": stop.frame_id, "expression": "self.name"}
        )["result"] == repr("queried-thread")
        session.request("setFunctionBreakpoints", {"breakpoints": []})
        session.request_continue()


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_continue_while_running(pyfile, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        value = 42  # @bp
        backchannel.send("running")
        assert backchannel.receive() == "finish"
        assert value == 42

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["bp"])
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        for iteration in range(2):
            response = session.request("continue", {"threadId": stop.thread_id})
            assert response["allThreadsContinued"] is True
            if iteration == 0:
                assert backchannel.receive() == "running"
        assert stop.thread_id in {
            thread["id"] for thread in session.request("threads")["threads"]
        }
        backchannel.send("finish")


@pytest.mark.parametrize("count", [1, 3])
def test_thread_count(pyfile, target, run, count):
    @pyfile
    def code_to_debug():
        import debuggee
        import threading
        import time
        import sys

        debuggee.setup()
        stop = False # noqa: F841

        def worker(tid, offset):
            i = 0
            global stop
            while not stop:
                time.sleep(0.01)
                i += 1

        threads = []
        if sys.argv[1] != "1":
            for i in [111, 222]:
                thread = threading.Thread(target=worker, args=(i, len(threads)))
                threads.append(thread)
                thread.start()
        print("check here")  # @bp
        stop = True  # noqa: F841

    with debug.Session() as session:
        with run(session, target(code_to_debug, args=[str(count)])):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop()
        threads = session.request("threads")
        assert len(threads["threads"]) == count
        session.request_continue()


def test_threads_request_after_thread_finished(pyfile, target, run):
    """The 'threads' request must work after a worker thread has terminated.

    Regression test for parity with upstream debugpy#1895: Python 3.14 renamed
    the private Thread._handle (used by pydevd to detect liveness via
    _handle.is_done()) to _os_thread_handle, which raised AttributeError and
    broke thread enumeration on 3.14. debugpy2 instead relies on the public
    threading.enumerate(), so a finished thread is handled correctly and the
    request keeps working across Python versions (including 3.14). This test runs
    on the free-threaded 3.14 build in CI, exercising that code path directly.
    """

    @pyfile
    def code_to_debug():
        import debuggee
        import threading

        debuggee.setup()

        def worker():
            pass

        t = threading.Thread(target=worker, name="short_lived")
        t.start()
        t.join()
        print("after join")  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        # The 'threads' request must succeed even though a worker thread has
        # already terminated (this is where upstream broke on 3.14). The main
        # thread on which we stopped must be reported.
        threads = session.request("threads")
        thread_ids = [t["id"] for t in threads["threads"]]
        assert stop.thread_id in thread_ids
        session.request_continue()


def test_terminated_threads_are_not_retained(pyfile, target, run):
    """Threads that have terminated must not accumulate in the registry.

    Regression test for microsoft/debugpy#1884: debugging a program that
    repeatedly creates and destroys short-lived threads (e.g. via
    asyncio.create_subprocess_shell) leaked memory because every thread the
    debugger ever saw was retained forever. debugpy2 now prunes DAP Thread
    objects whose underlying Python thread has terminated, so the 'threads'
    request reports only live threads no matter how many have come and gone.
    """

    @pyfile
    def code_to_debug():
        import debuggee
        import threading

        debuggee.setup()

        # Spin up and tear down many short-lived threads concurrently, so that
        # they have distinct OS thread idents (sequential threads would reuse a
        # single ident and collapse onto one debugger Thread object). Each runs
        # traced code and is therefore registered by the debugger.
        workers = [threading.Thread(target=lambda: None) for _ in range(30)]
        for t in workers:
            t.start()
        for t in workers:
            t.join()

        print("after churn")  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        threads = session.request("threads")["threads"]
        # Only live threads should remain - essentially just the main thread, and
        # certainly nowhere near the 30 that have come and gone. Without pruning
        # this list would contain ~31 entries.
        assert len(threads) <= 5
        assert stop.thread_id in [t["id"] for t in threads]
        session.request_continue()


@pytest.mark.parametrize("busy_handler", [False, True])
def test_last_worker_exits_without_more_requests_or_execution(
    pyfile, target, run, busy_handler
):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel
        import threading

        debuggee.setup()
        release = threading.Event()
        unblock = threading.Event()
        worker = threading.Thread(target=release.wait, name="last-worker")
        worker.start()
        backchannel.send("ready")
        assert backchannel.receive() == "finish"
        release.set()
        worker.join()
        backchannel.send("idle")
        assert backchannel.receive() == "done"
        unblock.set()
        assert backchannel.receive() == "exit"

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            pass

        assert backchannel.receive() == "ready"
        workers = [
            thread
            for thread in session.request("threads")["threads"]
            if thread["name"] == "last-worker"
        ]
        assert len(workers) == 1
        pending = None
        if busy_handler:
            pending = session.send_request(
                "evaluate",
                {
                    "expression": (
                        "(__import__('debuggee').backchannel.send('evaluating'), "
                        "unblock.wait())[1]"
                    ),
                    "context": "repl",
                },
            )
            assert backchannel.receive() == "evaluating"
        backchannel.send("finish")
        assert backchannel.receive() == "idle"
        session.wait_for_next_event(
            "thread",
            some.dict.containing(
                {"reason": "exited", "threadId": workers[0]["id"]}
            ),
            freeze=False,
        )
        backchannel.send("done")
        if pending is not None:
            pending.wait_for_response()
        backchannel.send("exit")



@pytest.mark.parametrize(
    "resume",
    [
        "default",
        "resume_all",
        pytest.param(
            "resume_one",
            marks=pytest.mark.skipif(
                _FREE_THREADED,
                reason="Reading a running thread's stack is unsafe without the GIL "
                "(free-threaded build); see frames.Thread.get_stack_trace.",
            ),
        ),
    ],
)
def test_step_multi_threads(pyfile, target, run, resume):
    @pyfile
    def code_to_debug():
        # After breaking on the thread 1, thread 2 should pause waiting for the event1 to be set,
        # so, when we step return on thread 1, the program should finish if all threads are resumed
        # or should keep waiting for the thread 2 to run if only thread 1 is resumed.

        import debuggee
        import threading

        debuggee.setup()
        event0 = threading.Event()
        event1 = threading.Event()
        event2 = threading.Event()
        event3 = threading.Event()

        def _thread1():
            while not event0.is_set():
                event0.wait(timeout=0.001)
            event1.set()  # @break_thread_1
            while not event2.is_set():
                event2.wait(timeout=0.001)
            # Note: we can only get here if thread 2 is also released.
            event3.set()

        def _thread2():
            event0.set()
            while not event1.is_set():
                event1.wait(timeout=0.001)
            event2.set()
            while not event3.is_set():
                event3.wait(timeout=0.001)

        threads = [
            threading.Thread(target=_thread1, name="thread1"),
            threading.Thread(target=_thread2, name="thread2"),
        ]
        for t in threads:
            t.start()

        for t in threads:
            t.join()

    with debug.Session() as session:
        if resume == "resume_all":
            session.config["steppingResumesAllThreads"] = True
        elif resume == "resume_one":
            session.config["steppingResumesAllThreads"] = False

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop()
        threads = session.request("threads")
        assert len(threads["threads"]) == 3

        thread_name_to_id = {t["name"]: t["id"] for t in threads["threads"]}
        assert stop.thread_id == thread_name_to_id["thread1"]

        if resume == "resume_one":
            session.request("stepOut", {"threadId": stop.thread_id})
            # Wait a second and check that threads are still there.
            time.sleep(1)

            stack_trace = session.request(
                "stackTrace", {"threadId": thread_name_to_id["thread1"]}
            )
            assert "_thread1" in [frame["name"] for frame in stack_trace["stackFrames"]]

            stack_trace = session.request(
                "stackTrace", {"threadId": thread_name_to_id["thread2"]}
            )
            assert "_thread2" in [frame["name"] for frame in stack_trace["stackFrames"]]

            session.request_continue()

        else:
            session.request("stepOut", {"threadId": stop.thread_id}, freeze=False)


@pytest.mark.parametrize("resume_all", [None, True])
def test_step_out_response_before_exit(pyfile, target, run, resume_all):
    @pyfile
    def code_to_debug():
        import debuggee
        import threading
        from debugpy.server.tracing import tracer

        debuggee.setup()
        step_out = tracer.step_out

        def step_out_then_wait(thread, granularity="line", *, single_thread=None):
            step_out(thread, granularity=granularity, single_thread=single_thread)
            # Park the daemon request handler until interpreter shutdown. The
            # step response must not depend on this call returning.
            threading.Event().wait()

        tracer.step_out = step_out_then_wait
        ready = threading.Event()
        finished = threading.Event()

        def worker():
            ready.wait()
            finished.set()  # @bp

        def other_worker():
            ready.set()
            finished.wait()

        threads = [
            threading.Thread(target=worker),
            threading.Thread(target=other_worker),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    with debug.Session() as session:
        if resume_all is not None:
            session.config["steppingResumesAllThreads"] = resume_all
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop("breakpoint")
        session.request("stepOut", {"threadId": stop.thread_id}, freeze=False)
        session.wait_for_terminated()
        if session.start_command == "launch":
            assert session.exit_code == 0


@pytest.mark.skipif(
    sys.platform not in ["win32", "darwin"] and not sys.platform.startswith("linux"),
    reason="Test not implemented for sys.platform=" + repr(sys.platform),
)
def test_multithread_stepping_single_stop(pyfile, target, run):
    """Stepping one thread while another runs user code must yield exactly one stop.

    Regression coverage for https://github.com/microsoft/debugpy/pull/1798
    (multithreaded stepping in 3.12+): with steppingResumesAllThreads, a busy
    second thread that is generating its own line/return events while the first
    thread is stepped must not produce spurious "stopped" events. Only the
    stepping thread reports a stop.
    """

    @pyfile
    def code_to_debug():
        import debuggee
        import threading

        debuggee.setup()
        started = threading.Event()
        stop_worker = threading.Event()

        def worker():
            started.set()
            n = 0
            while not stop_worker.is_set():
                n = n + 1  # busy user-code line events

        def stepper():
            started.wait()
            x = 1  # @bp
            y = 2  # @step
            stop_worker.set()
            return x + y

        threads = [
            threading.Thread(target=worker, name="worker"),
            threading.Thread(target=stepper, name="stepper"),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    with debug.Session() as session:
        session.config["steppingResumesAllThreads"] = True

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["bp"])

        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )

        session.request("next", {"threadId": stop.thread_id})
        step_stop = session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(code_to_debug, "step")]
        )
        assert step_stop.thread_id == stop.thread_id

        # Exactly two stops total (the breakpoint and the step) - the busy worker
        # thread must not have produced any spurious "stopped" events.
        stopped_events = session.timeline.all_occurrences_of(timeline.Event("stopped"))
        assert len(stopped_events) == 2

        session.request_continue()


@pytest.mark.skipif(
    sys.platform not in ["win32", "darwin"] and not sys.platform.startswith("linux"),
    reason="Test not implemented for sys.platform=" + repr(sys.platform),
)
def test_debug_this_thread(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy
        import sys
        import threading

        debuggee.setup()

        def foo(x):
            debugpy.debug_this_thread()
            event.set()  # @bp
            return 0

        event = threading.Event()

        if sys.platform == "win32":
            from ctypes import CFUNCTYPE, c_void_p, c_size_t, c_uint32, windll

            thread_func_p = CFUNCTYPE(c_uint32, c_void_p)
            thread_func = thread_func_p(
                foo
            )  # must hold a reference to wrapper during the call
            assert windll.kernel32.CreateThread(
                c_void_p(0),
                c_size_t(0),
                thread_func,
                c_void_p(0),
                c_uint32(0),
                c_void_p(0),
            )
        elif sys.platform == "darwin" or sys.platform.startswith("linux"):
            from ctypes import CDLL, CFUNCTYPE, POINTER, byref, c_int, c_void_p
            from ctypes.util import find_library

            libpthread = CDLL(find_library("pthread"))
            thread_func_p = CFUNCTYPE(c_void_p, c_void_p)
            thread_func = thread_func_p(
                foo
            )  # must hold a reference to wrapper during the call

            # pthread_t is opaque and pointer-sized on Linux/macOS; declare the
            # signature explicitly so ctypes uses the correct ABI rather than the
            # default int return/args.
            pthread_t = c_void_p
            libpthread.pthread_create.argtypes = [
                POINTER(pthread_t),
                c_void_p,
                thread_func_p,
                c_void_p,
            ]
            libpthread.pthread_create.restype = c_int

            thread_id = pthread_t()
            assert (
                libpthread.pthread_create(byref(thread_id), None, thread_func, None)
                == 0
            )
        else:
            pytest.fail(sys.platform)

        # Wait for the spawned native thread to call debugpy.debug_this_thread()
        # and hit the breakpoint. Use a bounded wait so a failure to attach the
        # thread surfaces as a direct error instead of hanging until the global
        # pytest timeout.
        assert event.wait(30), (
            "native thread never reached the debug_this_thread() breakpoint"
        )

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, [code_to_debug.lines["bp"]])

        session.wait_for_stop()
        session.request_continue()
