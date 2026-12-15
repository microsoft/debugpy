# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
from pathlib import PurePosixPath, PureWindowsPath

import pytest

import tests
from tests import debug, test_data
from tests.debug import runners, targets
from tests.patterns import some
from tests.timeline import Event


if not tests.full:

    @pytest.fixture(params=targets.all_named)
    def target(request):
        return request.param


def test_with_dot_remote_root(pyfile, long_tmpdir, target, run):
    @pyfile
    def code_to_debug():
        import os
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(os.path.abspath(__file__))
        print("done")  # @bp

    dir_local = long_tmpdir.mkdir("local")
    dir_remote = long_tmpdir.mkdir("remote")

    path_local = dir_local / "code_to_debug.py"
    path_remote = dir_remote / "code_to_debug.py"

    code_to_debug.copy(path_local)
    code_to_debug.copy(path_remote)

    with debug.Session() as session:
        session.config["pathMappings"] = [{"localRoot": dir_local, "remoteRoot": "."}]

        backchannel = session.open_backchannel()
        with run(session, target(path_remote), cwd=dir_remote):
            # Set breakpoints using local path. This tests that local paths are
            # mapped to remote paths.
            session.set_breakpoints(path_local, all)

        actual_path_remote = backchannel.receive()
        assert some.path(actual_path_remote) == path_remote

        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(some.dap.source(path_local), line="bp")],
        )

        session.request_continue()


@pytest.mark.parametrize("run", runners.all_attach_socket)
def test_cross_os_remote_paths(pyfile, long_tmpdir, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        value = 41  # @bp
        print(value + 1)

    remote_root = long_tmpdir.mkdir("remote project")
    remote_file = remote_root.mkdir("pkg with spaces") / "app.py"
    code_to_debug.copy(remote_file)
    if os.name == "nt":
        client_root = PurePosixPath("/__debugpy_client__/project")
    else:
        client_root = PureWindowsPath(r"Z:\__debugpy_client__\Project")
    client_file = str(client_root / "pkg with spaces" / "app.py")
    line = code_to_debug.lines["bp"]

    with debug.Session() as session:
        session.config["pathMappings"] = [
            {"localRoot": str(client_root), "remoteRoot": str(remote_root) + os.sep}
        ]
        with run(session, targets.Program(remote_file)):
            (bp,) = session.set_breakpoints(client_file, [line])
            assert bp["verified"]
            assert bp["source"]["path"] == client_file

        stop = session.wait_for_stop("breakpoint")
        frame = stop.frames[0]
        assert frame["line"] == line
        assert frame["source"]["path"] == client_file
        assert frame["source"]["sourceReference"] == 0
        session.request_continue()


def test_with_path_mappings(pyfile, long_tmpdir, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import os
        import sys
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(os.path.abspath(__file__))
        call_me_back_dir = backchannel.receive()
        sys.path.insert(0, call_me_back_dir)

        import call_me_back

        def call_func():
            print("break here")  # @bp

        call_me_back.call_me_back(call_func)  # @call_me_back
        print("done")

    dir_local = long_tmpdir.mkdir("local")
    dir_remote = long_tmpdir.mkdir("remote")

    path_local = dir_local / "code_to_debug.py"
    path_remote = dir_remote / "code_to_debug.py"

    code_to_debug.copy(path_local)
    code_to_debug.copy(path_remote)

    call_me_back_dir = test_data / "call_me_back"
    call_me_back_py = call_me_back_dir / "call_me_back.py"

    with debug.Session() as session:
        session.config["pathMappings"] = [
            {"localRoot": dir_local, "remoteRoot": dir_remote}
        ]

        backchannel = session.open_backchannel()
        with run(session, target(path_remote)):
            # Set breakpoints using local path. This tests that local paths are
            # mapped to remote paths.
            session.set_breakpoints(path_local, ["bp"])

        actual_path_remote = backchannel.receive()
        assert some.path(actual_path_remote) == path_remote
        backchannel.send(call_me_back_dir)

        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[
                some.dap.frame(
                    # Mapped files should not have a sourceReference, so that the IDE
                    # doesn't try to fetch them instead of opening the local file.
                    some.dap.source(path_local, sourceReference=0),
                    line="bp",
                ),
                some.dap.frame(
                    # Unmapped files should have a sourceReference, since there's no
                    # local file for the IDE to open.
                    some.dap.source(
                        call_me_back_py, sourceReference=some.int.not_equal_to(0)
                    ),
                    line="callback",
                ),
                some.dap.frame(
                    # Mapped files should not have a sourceReference, so that the IDE
                    # doesn't try to fetch them instead of opening the local file.
                    some.dap.source(path_local, sourceReference=0),
                    line="call_me_back",
                ),
            ],
        )

        response = session.request("modules", {})
        main_module = next(
            module for module in response["modules"] if module["name"] == "__main__"
        )
        main_event = Event(
            "module",
            some.dict.containing(
                {"reason": "new", "module": some.dict.containing({"name": "__main__"})}
            ),
        )
        session.timeline.wait_until_realized(main_event)
        main_events = session.all_occurrences_of(main_event)
        assert stop.frames[0]["moduleId"] == main_module["id"]
        assert stop.frames[2]["moduleId"] == main_module["id"]
        assert some.path(main_module["path"]) == path_remote
        assert len(main_events) == 1
        assert main_events[0].body["module"]["id"] == main_module["id"]
        assert some.path(main_events[0].body["module"]["path"]) == path_remote

        srcref = stop.frames[1]["source"]["sourceReference"]

        try:
            session.request("source", {"sourceReference": 0})
        except Exception as exc:
            assert "Source unavailable" in str(exc)
        else:
            pytest.fail("sourceReference=0 should not be valid")

        source = session.request("source", {"sourceReference": srcref})
        assert "def call_me_back(callback):" in source["content"]

        session.request_continue()


@pytest.mark.parametrize("framework", ["django", "jinja"])
@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_file_backed_template_path_mapping(
    pyfile, long_tmpdir, run, tracing_backend, framework
):
    local = long_tmpdir.mkdir("local")
    remote = long_tmpdir.mkdir("remote")
    local_template = local / "template.html"
    remote_template = remote / "template.html"
    local_template.write("static\n{{ value }}")
    local_template.copy(remote_template)

    @pyfile
    def code_to_debug():
        import sys
        from pathlib import Path
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        framework, filename = sys.argv[1:]
        path = Path(filename)
        if framework == "django":
            from django.template import Context, Engine, Origin, Template

            template = Template(
                path.read_text(), origin=Origin(filename), engine=Engine()
            )
        else:
            from jinja2 import Environment, FileSystemLoader

            template = Environment(
                loader=FileSystemLoader(str(path.parent))
            ).get_template(path.name)
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        if framework == "django":
            result = template.render(Context({"value": "mapped"}))
        else:
            result = template.render(value="mapped")
        assert result == "static\nmapped"
        backchannel.send("rendered")

    with debug.Session() as session:
        session.config[framework] = True
        session.config["pathMappings"] = [{"localRoot": local, "remoteRoot": remote}]
        backchannel = session.open_backchannel()
        with run(
            session,
            targets.Program(code_to_debug, args=[framework, str(remote_template)]),
        ):
            pass
        assert backchannel.receive() == "ready"
        bp = session.set_breakpoints(local_template, [2])[0]
        assert bp["verified"]
        assert bp["line"] == 2
        backchannel.send("render")
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(
                local_template,
                line=2,
                name="Django Template" if framework == "django" else "template",
            )],
        )
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert session.get_variable("value")["value"] == repr("mapped")
        session.request_continue()
        assert backchannel.receive() == "rendered"
