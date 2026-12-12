# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import subprocess
import sys

import pytest

from debugpy.common import messaging
from tests import debug
from tests.debug import runners
from tests.patterns import some


def test_adapter_exits_on_eof_while_waiting_for_listen_attach():
    with subprocess.Popen(
        [sys.executable, "-m", "debugpy.adapter"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as adapter:
        stream = messaging.JsonIOStream.from_process(adapter)
        try:
            # As in Session._start_channel(), wait for the initial socket report so
            # closing stdin cannot race the adapter's startup events.
            while stream.read_json().get("event") != "debugpySockets":
                pass

            stream.write_json(
                {
                    "seq": 1,
                    "type": "request",
                    "command": "initialize",
                    "arguments": {"adapterID": "debugpy"},
                }
            )
            stream.write_json(
                {
                    "seq": 2,
                    "type": "request",
                    "command": "attach",
                    "arguments": {"listen": {"host": "127.0.0.1", "port": 0}},
                }
            )
            while True:
                message = stream.read_json()
                if message.get("type") == "response":
                    assert message["success"], message
                if message.get("event") == "debugpyWaitingForServer":
                    break

            assert adapter.stdin is not None
            adapter.stdin.close()
            assert adapter.wait(timeout=5) == 0
        finally:
            if adapter.poll() is None:
                adapter.kill()


@pytest.mark.parametrize("run", runners.all_attach_socket)
def test_continue_on_disconnect_for_attach(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send("continued")  # @bp

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        session.disconnect()
        assert "continued" == backchannel.receive()


@pytest.mark.parametrize("run", runners.all_launch)
def test_exit_on_disconnect_for_launch(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import sys

        debuggee.setup()
        filename = sys.argv[1]  # @bp
        # Disconnect happens here; subsequent lines should not run.
        with open(filename, "w") as f:
            f.write("failed")

    filename = (code_to_debug.dirpath() / "failed.txt").strpath

    with debug.Session() as session:
        session.expected_exit_code = some.int
        with run(session, target(code_to_debug, args=[filename])):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        session.disconnect()

    assert not os.path.exists(filename)
