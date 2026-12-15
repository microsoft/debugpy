# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import sys

import pytest

from tests import debug
from tests.debug import runners, targets
from tests.patterns import some
from tests.timeline import Event


@pytest.mark.parametrize(
    "breakpoint, command",
    [(True, "continue"), (True, "next"), (False, "continue")],
    ids=["breakpoint-continue", "breakpoint-next", "entry"],
)
@pytest.mark.parametrize(
    "backend",
    [
        pytest.param(
            "monitoring",
            marks=pytest.mark.skipif(
                not hasattr(sys, "monitoring"), reason="Requires sys.monitoring"
            ),
        ),
        "settrace",
    ],
)
@pytest.mark.parametrize("run", runners.all_launch)
@pytest.mark.parametrize("target", targets.all_named)
def test_stop_on_entry(pyfile, run, target, backend, breakpoint, command):
    @pyfile
    def code_to_debug():
        value = 1  # @bp
        value += 1  # @step
        print(value)

    with debug.Session() as session:
        session.config["stopOnEntry"] = True
        session.config["redirectOutput"] = True
        session.config.env["DEBUGPY_USE_SETTRACE"] = (
            "1" if backend == "settrace" else "0"
        )

        with run(session, target(code_to_debug)):
            if breakpoint:
                session.set_breakpoints(code_to_debug, ["bp"])

        if breakpoint:
            stop = session.wait_for_stop(
                "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "bp")]
            )
            if command == "next":
                session.request("next", {"threadId": stop.thread_id})
                session.wait_for_stop(
                    "step", expected_frames=[some.dap.frame(code_to_debug, "step")]
                )
        else:
            session.wait_for_stop(
                "entry", expected_frames=[some.dap.frame(code_to_debug, 1)]
            )

        session.request_continue()
        occurrence = session.wait_for_next(Event("stopped") | Event("terminated"))
        assert occurrence.event == "terminated"
        assert session.output("stdout") == "2\n"


@pytest.mark.parametrize(
    "backend",
    [
        pytest.param(
            "monitoring",
            marks=pytest.mark.skipif(
                not hasattr(sys, "monitoring"), reason="Requires sys.monitoring"
            ),
        ),
        "settrace",
    ],
)
@pytest.mark.parametrize("run", runners.all_launch)
@pytest.mark.parametrize(
    "attach_before_classification", [False, True], ids=["normal", "attachment-first"]
)
def test_stop_on_entry_with_server_attachment(
    pyfile, tmpdir, run, backend, attach_before_classification
):
    @pyfile
    def sitecustomize():
        import os

        marker = os.environ.pop("DEBUGPY_TEST_CLASSIFICATION_MARKER", None)
        if marker is not None:
            from pathlib import Path
            import threading

            from debugpy.adapter import servers, sessions

            attached = threading.Event()
            classified = threading.Event()
            create_connection = servers.Connection.__init__
            attach_to_session = servers.Connection.attach_to_session
            get_session = sessions.get

            def create(connection, sock):
                try:
                    create_connection(connection, sock)
                finally:
                    classified.set()

            def attach(connection, session):
                attach_to_session(connection, session)
                attached.set()
                assert classified.wait(10), "server classification did not finish"

            def get(pid):
                with servers._lock:
                    connection = next(
                        (
                            candidate
                            for candidate in servers._connections
                            if candidate.pid == pid
                        ),
                        None,
                    )
                if connection is not None:
                    # The client attaches the published server before classification.
                    assert attached.wait(10), "client did not attach the server"
                session = get_session(pid)
                if connection is not None:
                    assert connection.server is not None
                    assert connection.server.session is session
                    assert session.pid == pid
                    Path(marker).write_text(str(pid))
                return session

            servers.Connection.__init__ = create
            servers.Connection.attach_to_session = attach
            sessions.get = get

    @pyfile
    def code_to_debug():
        from debuggee import backchannel  # @bp

        backchannel.send("done")

    marker = tmpdir.join("classified")
    with debug.Session() as session:
        session.config["stopOnEntry"] = True
        session.config.env["DEBUGPY_USE_SETTRACE"] = (
            "1" if backend == "settrace" else "0"
        )
        if attach_before_classification:
            session.spawn_adapter.env.prepend_to("PYTHONPATH", sitecustomize.dirname)
            session.spawn_adapter.env["DEBUGPY_TEST_CLASSIFICATION_MARKER"] = (
                marker.strpath
            )
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug)):
            pass

        session.wait_for_stop(
            "entry", expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )
        if attach_before_classification:
            assert marker.check(file=True), "classification ordering was not exercised"
        session.request_continue()
        assert backchannel.receive() == "done"
        session.wait_for_next_event("terminated")
