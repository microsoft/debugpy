# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import sys

import pytest

from tests import debug
from tests.debug import runners, targets
from tests.patterns import some

pytestmark = pytest.mark.skipif(
    not hasattr(sys, "set_lazy_imports"),
    reason="PEP 810 lazy imports require Python 3.15+",
)


@pytest.mark.parametrize("run", runners.all)
@pytest.mark.parametrize("target", targets.all_named)
def test_lazy_imports_all(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(sys.get_lazy_imports())  # @bp

    with debug.Session() as session:
        session.spawn_adapter.env["PYTHON_LAZY_IMPORTS"] = "all"
        env = (
            session.config.env
            if run.request == "launch"
            else session.spawn_debuggee.env
        )
        env["PYTHON_LAZY_IMPORTS"] = "all"

        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        session.request_continue()
        assert backchannel.receive() == "all"


@pytest.mark.parametrize("lazy_mode", ["normal", "all"])
def test_inspecting_lazy_import_does_not_resolve_it(pyfile, tracing_backend, lazy_mode):
    @pyfile
    def code_to_debug():
        import sys

        attempts = []

        class ImportAttemptRecorder:
            def find_spec(self, fullname, path=None, target=None):
                if fullname == "_debugpy_lazy_missing_module":
                    attempts.append(fullname)

        sys.meta_path.insert(0, ImportAttemptRecorder())
        # pyfile makes this a module-level PEP 810 declaration.
        __lazy_modules__ = ["_debugpy_lazy_missing_module"]  # noqa: F841
        import _debugpy_lazy_missing_module as pending

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(sys.get_lazy_imports())  # @bp
        backchannel.send("_debugpy_lazy_missing_module" in sys.modules)
        backchannel.send(list(attempts))
        try:
            backchannel.send(pending)
        except ModuleNotFoundError as exc:
            backchannel.send(exc.name)
        backchannel.send(list(attempts))

    with debug.Session() as session:
        session.spawn_adapter.env["PYTHON_LAZY_IMPORTS"] = lazy_mode
        session.config.env["PYTHON_LAZY_IMPORTS"] = lazy_mode
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="bp")]
        )
        pending = session.get_variable("pending", frame_id=stop.frame_id)
        assert pending["type"] == "lazy_import"
        assert pending["value"] == "<lazy_import '_debugpy_lazy_missing_module'>"
        session.request_continue()
        assert backchannel.receive() == lazy_mode
        assert backchannel.receive() is False
        assert backchannel.receive() == []
        assert backchannel.receive() == "_debugpy_lazy_missing_module"
        assert backchannel.receive() == ["_debugpy_lazy_missing_module"]
