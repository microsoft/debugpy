# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
from pathlib import PurePosixPath, PureWindowsPath

import pytest

import debugpy
import tests
from tests import debug, test_data
from debugpy.common import json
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


@pytest.mark.parametrize(
    "method,client_mapping,server_setting",
    [
        (method, client_mapping, "pathMappings")
        for method in ("api", "cli")
        for client_mapping in ("omitted", "explicit", "empty")
    ]
    + [
        ("api", "omitted", "remoteRoot"),
        ("api", "dot", "remoteRoot"),
        ("api", "explicit", "remoteRoot"),
        ("api", "empty", "remoteRoot"),
        ("cli", "dot", "remoteRoot"),
        ("env", "dot", "DEBUGPY_REMOTE_ROOT"),
        ("env", "dot", "PYDEVD_REMOTE_ROOT"),
    ],
)
def test_server_path_mappings_with_separate_cwd(
    pyfile, long_tmpdir, method, client_mapping, server_setting, tracing_backend
):
    @pyfile
    def code_to_debug():
        import os

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(os.getcwd())
        backchannel.send(os.path.abspath(__file__))
        print("sandbox")  # @bp

    project = long_tmpdir.mkdir("project")
    sandbox = long_tmpdir.mkdir("sandbox")
    override = long_tmpdir.mkdir("override")
    cwd = long_tmpdir.mkdir("cwd")
    project_file = project / "code_to_debug.py"
    sandbox_file = sandbox / "code_to_debug.py"
    code_to_debug.copy(project_file)
    code_to_debug.copy(sandbox_file)
    if server_setting == "pathMappings":
        startup = {
            "pathMappings": [{"localRoot": str(project), "remoteRoot": str(sandbox)}]
        }
    elif server_setting == "remoteRoot":
        startup = {"remoteRoot": str(sandbox)}
    else:
        startup = {}
    line = code_to_debug.lines["bp"]

    with debug.Session() as session:
        session.exit_code_unavailable = "API attach does not own the entry point."
        if client_mapping == "explicit":
            session.config["pathMappings"] = [
                {"localRoot": str(override), "remoteRoot": str(sandbox)}
            ]
        elif client_mapping == "dot":
            session.config["pathMappings"] = [
                {"localRoot": str(project), "remoteRoot": "."}
            ]
        elif client_mapping == "empty":
            session.config["pathMappings"] = []
        backchannel = session.open_backchannel()
        if method == "env":
            session.spawn_debuggee.env[server_setting] = str(sandbox)
        if method != "cli":
            setup = f"""
import debugpy
debugpy.configure({startup!r})
debugpy.listen(("127.0.0.1", 0))
debugpy.wait_for_client()
"""
            session.spawn_debuggee([sandbox_file], cwd=cwd, setup=setup)
        else:
            (name, value), = startup.items()
            session.spawn_debuggee(
                [
                    os.path.dirname(debugpy.__file__),
                    "--listen",
                    "127.0.0.1:0",
                    "--wait-for-client",
                    "--configure-" + name,
                    json.dumps(value) if isinstance(value, list) else value,
                    sandbox_file,
                ],
                cwd=cwd,
            )
        session.expect_server_socket()
        host, port = session.wait_for_adapter_socket()
        session.config["connect"] = {"host": host, "port": port}
        session.connect_to_adapter((host, port))
        with session.request_attach():
            assert ("pathMappings" in session.config) == (client_mapping != "omitted")
            if client_mapping == "explicit":
                breakpoint_path = override / "code_to_debug.py"
            elif client_mapping == "empty" or (
                client_mapping == "omitted" and server_setting == "remoteRoot"
            ):
                breakpoint_path = sandbox_file
            else:
                breakpoint_path = project_file
            (bp,) = session.set_breakpoints(breakpoint_path, [line])
            assert bp["verified"]
            assert some.path(bp["source"]["path"]) == breakpoint_path

        assert some.path(backchannel.receive()) == cwd
        assert some.path(backchannel.receive()) == sandbox_file
        stop = session.wait_for_stop("breakpoint")
        assert stop.frames[0]["line"] == line
        assert some.path(stop.frames[0]["source"]["path"]) == breakpoint_path
        if client_mapping in ("explicit", "dot") or (
            client_mapping == "omitted" and server_setting == "pathMappings"
        ):
            assert stop.frames[0]["source"]["sourceReference"] == 0
        elif server_setting == "remoteRoot":
            reference = stop.frames[0]["source"]["sourceReference"]
            assert reference > 0
            content = session.request("source", {"sourceReference": reference})["content"]
            assert 'print("sandbox")' in content
        session.request_continue()


def test_attach_without_server_or_client_path_mappings(pyfile, long_tmpdir):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send("ready")
        print("ordinary")  # @bp

    project = long_tmpdir.mkdir("project")
    source = project / "code_to_debug.py"
    code_to_debug.copy(source)
    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with runners.attach_connect["api"](session, targets.Program(source)):
            assert "pathMappings" not in session.config
            (bp,) = session.set_breakpoints(source, [code_to_debug.lines["bp"]])
            assert bp["verified"]
        assert backchannel.receive() == "ready"
        stop = session.wait_for_stop("breakpoint")
        assert some.path(stop.frames[0]["source"]["path"]) == source
        session.request_continue()


@pytest.mark.parametrize("method", ["api", "cli"])
@pytest.mark.parametrize("setting", ["pathMappings", "remoteRoot", "override", "empty"])
def test_server_path_defaults_reach_automatic_subprocess(
    pyfile, long_tmpdir, method, setting, tracing_backend
):
    @pyfile
    def code_to_debug():
        import os
        import subprocess
        import sys

        import debuggee

        def stop():
            print("sandbox")  # @bp

        if sys.argv[1:] == ["child"]:
            from debuggee import backchannel

            backchannel.send(os.getpid())
            stop()
        else:
            debuggee.setup()
            stop()
            subprocess.Popen([sys.executable, __file__, "child"]).wait()

    project = long_tmpdir.mkdir("project")
    sandbox = long_tmpdir.mkdir("sandbox")
    override = long_tmpdir.mkdir("override")
    project_file = project / "code_to_debug.py"
    sandbox_file = sandbox / "code_to_debug.py"
    code_to_debug.copy(project_file)
    code_to_debug.copy(sandbox_file)
    line = code_to_debug.lines["bp"]
    expected_path = sandbox_file if setting == "empty" else project_file
    if setting == "remoteRoot":
        startup = {"remoteRoot": str(sandbox)}
    else:
        local = override if setting == "override" else project
        startup = {"pathMappings": [{"localRoot": str(local), "remoteRoot": str(sandbox)}]}

    with debug.Session() as parent:
        parent.config["subProcess"] = True
        if setting == "remoteRoot":
            parent.config["pathMappings"] = [
                {"localRoot": str(project), "remoteRoot": "."}
            ]
        elif setting == "override":
            parent.config["pathMappings"] = [
                {"localRoot": str(project), "remoteRoot": str(sandbox)}
            ]
        elif setting == "empty":
            parent.config["pathMappings"] = []
        backchannel = parent.open_backchannel()
        with runners.attach_connect[method](
            parent, targets.Program(sandbox_file), startup_config=startup
        ):
            (bp,) = parent.set_breakpoints(expected_path, [line])
            assert bp["verified"]

        parent_stop = parent.wait_for_stop("breakpoint")
        assert some.path(parent_stop.frames[0]["source"]["path"]) == expected_path
        if setting != "empty":
            assert parent_stop.frames[0]["source"]["sourceReference"] == 0
        parent.request_continue()

        child_config = parent.wait_for_next_event("debugpyAttach")
        if setting == "pathMappings":
            assert "pathMappings" not in child_config
        else:
            assert child_config["pathMappings"] == parent.config["pathMappings"]
        parent.proceed()
        with debug.Session(child_config) as child:
            with child.start():
                (bp,) = child.set_breakpoints(expected_path, [line])
                assert bp["verified"]
                assert some.path(bp["source"]["path"]) == expected_path

            assert backchannel.receive() == child_config["subProcessId"]
            child_stop = child.wait_for_stop("breakpoint")
            assert child_stop.frames[0]["line"] == line
            assert some.path(child_stop.frames[0]["source"]["path"]) == expected_path
            if setting != "empty":
                assert child_stop.frames[0]["source"]["sourceReference"] == 0
            child.request_continue()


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
