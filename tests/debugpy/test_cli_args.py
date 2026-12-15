# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest

from tests import debug
from tests.debug import runners, targets


def test_cli_options_with_no_debugger():
    # In a process that was not launched through the debugpy CLI entry point,
    # there are no CLI options to report.
    import debugpy

    assert debugpy.get_cli_options() is None


@pytest.mark.parametrize("target", targets.all)
@pytest.mark.parametrize("run", runners.all_launch)
def test_cli_options_when_cli_launched(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import dataclasses

        import debuggee
        from debuggee import backchannel

        import debugpy

        debuggee.setup()
        options = debugpy.get_cli_options()
        backchannel.send(
            None if options is None else dataclasses.asdict(options)
        )

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            pass

        options = backchannel.receive()
        assert options is not None
        # The launcher always connects back to the adapter.
        assert options["mode"] == "connect"
        assert options["target_kind"] in ("file", "module", "code")
        # address is serialized from a (host, port) tuple.
        assert len(options["address"]) == 2
