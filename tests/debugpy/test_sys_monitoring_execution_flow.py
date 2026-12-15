# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest

from tests import debug
from tests.debug import runners, targets
from tests.patterns import some


@pytest.mark.parametrize("run", runners.all_launch)
def test_pause_continue_emits_continued(pyfile, run):

    @pyfile
    def code_to_debug():
        import debuggee
        import time
        from debuggee import backchannel, scratchpad

        debuggee.setup()

        scratchpad["exit"] = False
        backchannel.send("ready")

        while not scratchpad["exit"]:
            time.sleep(0.05)

    with debug.Session() as session:
        backchannel = session.open_backchannel()

        with run(session, targets.Program(code_to_debug)):
            pass

        assert backchannel.receive() == "ready"

        session.request("pause", freeze=False)
        session.wait_for_stop("pause")

        # Set exit while stopped so the debuggee can finish promptly after resume.
        session.scratchpad["exit"] = True

        session.request_continue()

        continued = session.wait_for_next_event(
            "continued",
            body=some.dict.containing(
                {
                    "threadId": some.int,
                    "allThreadsContinued": True,
                }
            ),
            freeze=False,
        )
        assert continued == some.dict.containing({"allThreadsContinued": True})

        session.wait_for_next_event("terminated")
        session.proceed()
