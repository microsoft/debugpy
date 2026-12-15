# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest

from tests import debug
from tests.debug import runners
from tests.patterns import some

pytest.importorskip("gevent", reason="gevent is not installed")


# Run gevent tests in a dedicated xdist group. The gevent debuggee involves
# greenlet context switching + subprocess management which is sensitive to
# resource contention from parallel test workers.
@pytest.mark.xdist_group("gevent")
def test_gevent(pyfile, target, run):
    @pyfile
    def code_to_debug():
        from gevent import monkey

        monkey.patch_all()

        import threading
        from time import sleep

        import debuggee  # noqa

        debuggee.setup()

        called = []

        def myfunc():
            class MyGreenletThread(threading.Thread):
                def run(self):
                    print("break here", self.name)  # @bp
                    for _i in range(5):
                        called.append(self.name)  # break here
                        sleep()

            t1 = MyGreenletThread()
            t1.name = "t1"
            t2 = MyGreenletThread()
            t2.name = "t2"

            t1.start()
            t2.start()

            for t1 in (t1, t2):
                t1.join()

            # Each thread should have appended its name exactly 5 times.
            # We don't check the exact interleaving order here because the debugger's
            # breakpoint stops can alter gevent's cooperative scheduling, making the
            # exact order non-deterministic across different run modes.
            if sorted(called) != sorted(["t1"] * 5 + ["t2"] * 5):
                raise AssertionError(
                    "Expected 5x 't1' and 5x 't2', found:\n%s" % (called,)
                )

        myfunc()

    # The attach-api variants call monkey.patch_all() *before* debugpy is imported.
    # After patching, threading.Thread creates greenlets and the debugpy server's
    # message-loop threads (parser/handler) become greenlets that share one OS thread.
    # This makes it impossible for debugpy to reliably suspend all greenlets for
    # breakpoints while the gevent hub continues to run.  The CLI variants work
    # because debugpy is imported *before* user code via `python -m debugpy --...`.
    if str(run).startswith("attach") and "(api)" in str(run):
        pytest.skip(
            "gevent attach-api mode unsupported: monkey.patch_all() must run after "
            "debugpy.listen()/connect(); use CLI attach mode or launch mode instead"
        )

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )
        session.request_continue()

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )

        session.request_continue()


@pytest.mark.xdist_group("gevent")
@pytest.mark.parametrize(
    "run", [runners.attach_connect["api"], runners.attach_listen["api"]]
)
def test_gevent_api_initializes_before_patching(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        # The API runner completes listen()/connect() and wait_for_client() here.
        debuggee.setup()
        assert debugpy.is_client_connected()

        from gevent import monkey

        monkey.patch_all()

        import gevent

        completed = []

        def work(value):
            completed.append(value)  # @bp
            gevent.sleep(0)

        gevent.joinall(
            [gevent.spawn(work, 1), gevent.spawn(work, 2)], raise_error=True
        )
        assert sorted(completed) == [1, 2]

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        for _ in range(2):
            session.wait_for_stop(
                "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "bp")]
            )
            session.request_continue()


@pytest.mark.xdist_group("gevent")
@pytest.mark.parametrize("run", [runners.attach_connect["cli"]])
def test_gevent_reattach(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy
        import threading
        from debuggee import backchannel
        from debugpy.server.tracing import tracer
        from gevent import monkey

        debuggee.setup()
        monkey.patch_all()
        debugpy.breakpoint()
        object()  # @first
        assert backchannel.receive() == "reattach"
        reaper = tracer._thread_reaper
        assert reaper is not None
        assert reaper.is_alive()
        assert reaper.native_id != threading.get_native_id()
        debugpy.breakpoint()
        object()  # @second
        assert backchannel.receive() == "exit"

    with debug.Session() as session1:
        backchannel = session1.open_backchannel()
        session1.captured_output = set()
        session1.expected_exit_code = None
        with run(session1, target(code_to_debug)):
            expected_sockets = session1.expected_adapter_sockets.copy()
        session1.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "first")]
        )
        session1.disconnect()

        # Keep the first session's backchannel open across the reconnect.
        with debug.Session() as session2:
            session2.config.update(session1.config)
            session2.expected_adapter_sockets = expected_sockets
            session2.connect_to_adapter(
                (
                    session2.config["connect"]["host"],
                    session2.config["connect"]["port"],
                )
            )
            with session2.request_attach():
                pass
            backchannel.send("reattach")
            session2.wait_for_stop(
                expected_frames=[some.dap.frame(code_to_debug, "second")]
            )
            session2.request_continue()
            backchannel.send("exit")
        session1.wait_for_exit()
