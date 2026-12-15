# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest
import sys

from debugpy.common import sockets
from tests import debug
from tests.debug import runners, targets
from tests.patterns import some


pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="Windows exclusive listener restart"
)


@pytest.mark.parametrize("run", runners.all_attach_connect)
@pytest.mark.parametrize("shutdown", ["normal", "kill"])
def test_same_port_restart(pyfile, monkeypatch, run, shutdown):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(debuggee.session_id)
        assert backchannel.receive() == "exit"
        print("finished")  # @finished

    host = runners.attach_connect.host
    with sockets.create_server(host) as reservation:
        _, port = sockets.get_address(reservation)
    monkeypatch.setattr(runners.attach_connect, "port", port)
    program = targets.Program(code_to_debug)

    # Exiting the first Session would wait for its adapter to release the port,
    # masking the restart race. Keep it open until the replacement has run.
    with debug.Session() as original, debug.Session() as replacement:
        original_backchannel = original.open_backchannel()
        replacement_backchannel = replacement.open_backchannel()
        with run(original, program):
            pass
        assert original_backchannel.receive() == original.id

        if shutdown == "normal":
            original_backchannel.send("exit")
        else:
            original.expected_exit_code = some.int
            original.exit_code_unavailable = "The debuggee is forcibly killed."
            original.proceed()
            original.debuggee.kill()
        original.wait_for_terminated()
        original.disconnect(force=shutdown == "kill")

        with run(replacement, program):
            replacement.set_breakpoints(code_to_debug, ["finished"])

        assert (
            original.config["connect"]
            == replacement.config["connect"]
            == {
                "host": host,
                "port": port,
            }
        )
        assert replacement_backchannel.receive() == replacement.id
        replacement_backchannel.send("exit")
        replacement.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="finished")],
        )
        replacement.request_continue()

    if shutdown == "normal":
        assert original.debuggee.returncode == 0
    else:
        assert original.debuggee.returncode != 0
    assert replacement.debuggee.returncode == 0
