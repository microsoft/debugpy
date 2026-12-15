# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import errno
import os
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from debugpy.common.messaging import MessageHandlingError
from tests import debug
from tests.debug import runners, targets
from tests.patterns import some
from tests.timeline import Event


@pytest.fixture(params=[runners.launch, runners.attach_connect["cli"]])
def run(request):
    return (
        request.param.with_options(console="internalConsole")
        if (request.param.request == "launch")
        else request.param
    )


def make_alias(physical, directory, kind):
    if kind == "file":
        directory.mkdir()
        link = directory / f"{physical.stem}-link{physical.suffix}"
        target = physical
    else:
        link = directory
        target = physical.parent
    try:
        link.symlink_to(target, target_is_directory=kind == "directory")
    except OSError as exc:
        if exc.errno in (errno.EPERM, errno.EACCES, errno.ENOSYS, errno.ENOTSUP) or (
            getattr(exc, "winerror", None) == 1314
        ):
            pytest.skip(f"Symlink creation unavailable: {exc}")
        raise
    return link if kind == "file" else link / physical.name


@pytest.fixture(params=["file", "directory"])
def linked_source(request, tmp_path):
    def create(code):
        physical = tmp_path / "physical" / "app.py"
        physical.parent.mkdir()
        physical.write_text(
            Path(str(code)).read_text(encoding="utf-8"), encoding="utf-8"
        )
        alias = make_alias(physical, tmp_path / "workspace", request.param)
        return physical, alias

    return create


@pytest.mark.parametrize("run", [runners.launch], indirect=True)
def test_logical_policy_without_symlinks(pyfile, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        print("done")  # @bp

    expected = str(Path(str(code_to_debug)).absolute())
    with debug.Session() as session:
        session.config["resolveSymlinks"] = False
        with run(session, targets.Program(code_to_debug)):
            (bp,) = session.set_breakpoints(code_to_debug, ["bp"])
            assert bp["verified"]
            assert bp["source"]["path"] == expected
        stop = session.wait_for_stop("breakpoint")
        assert stop.frames[0]["source"] == {"path": expected}
        session.request_continue()


# Representative launch/attach and file/directory cases; the unit tests
# cover the full policy matrix.
@pytest.mark.parametrize(
    "linked_source,run,setting,runtime_alias",
    [
        ("file", runners.attach_connect["cli"], True, True),
        ("file", runners.launch, False, True),
        ("directory", runners.attach_connect["cli"], (), False),
        ("directory", runners.launch, False, False),
    ],
    indirect=["linked_source", "run"],
)
def test_source_identity(pyfile, linked_source, run, setting, runtime_alias):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        value = 41
        value += 1  # @log
        print(value)  # @bp

    physical, alias = linked_source(code_to_debug)
    runtime = alias if runtime_alias else physical
    expected = str(alias if setting is False else physical)
    lines = code_to_debug.lines
    with debug.Session() as session:
        if setting != ():
            session.config["resolveSymlinks"] = setting
        with run(session, targets.Program(str(runtime))):
            response = session.request(
                "setBreakpoints",
                {
                    "source": {"path": str(alias)},
                    "breakpoints": [
                        {"line": lines["log"], "logMessage": "identity={value}"},
                        {"line": lines["bp"]},
                    ],
                },
            )
            for bp in response["breakpoints"]:
                assert bp["verified"]
                assert bp["source"]["path"] == expected

        stop = session.wait_for_stop("breakpoint")
        assert stop.frames[0]["line"] == lines["bp"]
        assert stop.frames[0]["source"]["path"] == expected
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        local = next(scope for scope in scopes if scope["name"] == "local")
        assert local["source"]["path"] == expected
        log_events = session.all_occurrences_of(
            Event("output", some.dict.containing({"line": lines["log"]}))
        )
        assert len(log_events) == 1
        assert log_events[0].body["source"]["path"] == expected
        assert "identity=41" in log_events[0].body["output"]
        modules = session.request("modules", {})["modules"]
        main = next(module for module in modules if module["name"] == "__main__")
        assert main["path"] == str(alias if setting is False else runtime)
        module_event = Event(
            "module",
            some.dict.containing(
                {"reason": "new", "module": some.dict.containing({"id": main["id"]})}
            ),
        )
        session.timeline.wait_until_realized(module_event)
        (event,) = session.all_occurrences_of(module_event)
        assert event.body["module"]["path"] == main["path"]
        assert Path(expected).read_text(encoding="utf-8") == physical.read_text(
            encoding="utf-8"
        )
        session.request_continue()


@pytest.mark.parametrize("linked_source,run", [("file", runners.launch)], indirect=True)
def test_exception_source_identity(pyfile, linked_source, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()
        debugpy.breakpoint()
        try:
            raise ValueError("identity")  # @exception
        except ValueError:
            pass

    physical, alias = linked_source(code_to_debug)
    with debug.Session() as session:
        session.config["resolveSymlinks"] = False
        with run(session, targets.Program(str(physical))):
            session.set_breakpoints(str(alias), [])
        session.wait_for_stop("breakpoint")
        session.request("setExceptionBreakpoints", {"filters": ["raised"]})
        session.request_continue()
        stop = session.wait_for_stop("exception")
        assert stop.frames[0]["source"]["path"] == str(alias)
        info = session.request("exceptionInfo", {"threadId": stop.thread_id})
        assert info["details"]["source"] == str(alias)
        session.request_continue()


@pytest.mark.parametrize(
    "framework,kind,run,setting",
    [
        ("django", "directory", runners.attach_connect["cli"], False),
        ("jinja", "file", runners.launch, False),
    ],
    indirect=["run"],
)
def test_template_exception_source_identity(
    pyfile, tmp_path, run, setting, kind, framework
):
    @pyfile
    def code_to_debug():
        import sys
        from pathlib import Path
        import debuggee
        import debugpy

        framework, filename = sys.argv[1:]
        if framework == "django":
            from django.template import Engine, Origin, Template, TemplateSyntaxError

            django_engine = Engine(debug=True)
        else:
            from jinja2 import Environment, TemplateSyntaxError

            jinja_engine = Environment()
        text = Path(filename).read_text(encoding="utf-8")
        debuggee.setup()
        debugpy.breakpoint()
        try:
            if framework == "django":
                Template(text, origin=Origin(filename), engine=django_engine)
            else:
                jinja_engine.compile(text, filename=filename)
        except TemplateSyntaxError:
            pass

    physical = tmp_path / "physical" / "template.html"
    physical.parent.mkdir()
    physical.write_text("{% invalid_tag %}\n", encoding="utf-8")
    alias = make_alias(physical, tmp_path / "workspace", kind)
    expected = str(alias if setting is False else physical)
    with debug.Session() as session:
        session.config[framework] = True
        if setting != ():
            session.config["resolveSymlinks"] = setting
        with run(session, targets.Program(code_to_debug, args=[framework, str(alias)])):
            pass
        session.wait_for_stop("breakpoint")
        session.request("setExceptionBreakpoints", {"filters": ["raised"]})
        session.request_continue()
        stop = session.wait_for_stop("exception")
        assert stop.frames[0]["source"]["path"] == expected
        info = session.request("exceptionInfo", {"threadId": stop.thread_id})
        assert info["details"]["source"] == expected
        session.request("setExceptionBreakpoints", {"filters": []})
        session.request_continue()


@pytest.mark.parametrize(
    "linked_source,run",
    [("directory", runners.attach_connect["cli"])],
    indirect=True,
)
def test_runtime_alias_matches_physical_client_path(pyfile, linked_source, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        print("done")  # @bp

    physical, alias = linked_source(code_to_debug)
    with debug.Session() as session:
        session.config["resolveSymlinks"] = False
        with run(session, targets.Program(str(alias))):
            (bp,) = session.set_breakpoints(str(physical), [code_to_debug.lines["bp"]])
            assert bp["verified"]
            assert bp["source"]["path"] == str(physical)
        stop = session.wait_for_stop("breakpoint")
        assert stop.frames[0]["source"]["path"] == str(physical)
        session.request_continue()


@pytest.mark.parametrize(
    "linked_source,run,setting",
    [
        ("file", runners.launch, False),
        ("file", runners.attach_connect["cli"], True),
        ("directory", runners.launch, ()),
        ("directory", runners.attach_connect["cli"], False),
    ],
    indirect=["linked_source", "run"],
)
def test_symlink_path_mapping(pyfile, linked_source, run, setting):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        print("done")  # @bp

    physical, alias = linked_source(code_to_debug)
    client_root = (
        PurePosixPath("/__editor__/project")
        if os.name == "nt"
        else PureWindowsPath(r"Z:\Editor\Project")
    )
    client = str(client_root / alias.name)
    with debug.Session() as session:
        if setting != ():
            session.config["resolveSymlinks"] = setting
        session.config["pathMappings"] = [
            {"localRoot": str(client_root), "remoteRoot": str(alias.parent)}
        ]
        with run(session, targets.Program(str(physical))):
            (bp,) = session.set_breakpoints(client, [code_to_debug.lines["bp"]])
            assert bp["verified"]
            assert bp["source"]["path"] == client

        stop = session.wait_for_stop("breakpoint")
        source = stop.frames[0]["source"]
        if setting is False or alias.parent.is_symlink():
            assert source == {"path": client, "sourceReference": 0}
        else:
            assert source["path"] == str(physical)
            assert source["sourceReference"] > 0
            assert (
                "done"
                in session.request(
                    "source", {"sourceReference": source["sourceReference"]}
                )["content"]
            )
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        local = next(scope for scope in scopes if scope["name"] == "local")
        assert local["source"]["path"] == (
            client if setting is False else str(physical)
        )
        session.request_continue()


@pytest.mark.parametrize("setting", [False, True])
@pytest.mark.parametrize("run", [runners.launch], indirect=True)
def test_mapped_scope_path_without_symlinks(pyfile, run, setting):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        print("done")  # @bp

    physical = str(Path(str(code_to_debug)).resolve())
    client_root = "/__editor__/project"
    client = f"{client_root}/{Path(physical).name}"
    with debug.Session() as session:
        session.config["resolveSymlinks"] = setting
        session.config["pathMappings"] = [
            {"localRoot": client_root, "remoteRoot": str(Path(physical).parent)}
        ]
        with run(session, targets.Program(code_to_debug)):
            (bp,) = session.set_breakpoints(client, [code_to_debug.lines["bp"]])
            assert bp["verified"]
        stop = session.wait_for_stop("breakpoint")
        assert stop.frames[0]["source"] == {"path": client, "sourceReference": 0}
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        local = next(scope for scope in scopes if scope["name"] == "local")
        assert local["source"] == (
            {"path": client, "sourceReference": 0}
            if setting is False
            else {"path": physical}
        )
        session.request_continue()


@pytest.mark.parametrize(
    "linked_source,run",
    [("directory", runners.attach_connect["cli"])],
    indirect=True,
)
def test_first_alias_and_canonical_breakpoint_replacement(
    pyfile, linked_source, tmp_path, run
):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        value = 1  # @first
        value += 1  # @second
        print(value)

    physical, first = linked_source(code_to_debug)
    kind = "directory" if first.parent.is_symlink() else "file"
    second = make_alias(physical, tmp_path / "second", kind)
    with debug.Session() as session:
        session.config["resolveSymlinks"] = False
        with run(session, targets.Program(str(physical))):
            session.set_breakpoints(str(first), [code_to_debug.lines["first"]])
            (bp,) = session.set_breakpoints(
                str(second), [code_to_debug.lines["second"]]
            )
            assert bp["source"]["path"] == str(first)
        stop = session.wait_for_stop("breakpoint")
        assert stop.frames[0]["line"] == code_to_debug.lines["second"]
        assert stop.frames[0]["source"]["path"] == str(first)
        session.set_breakpoints(str(second), [])
        session.request_continue()


@pytest.mark.parametrize("linked_source,run", [("file", runners.launch)], indirect=True)
def test_unmapped_source_reference_reads_target_and_reports_missing_source(
    pyfile, linked_source, tmp_path, run
):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()
        debugpy.breakpoint()
        print("source lookup")  # @bp

    physical, alias = linked_source(code_to_debug)
    with debug.Session() as session:
        session.config["resolveSymlinks"] = False
        session.config["pathMappings"] = [
            {"localRoot": "/client", "remoteRoot": str(tmp_path / "other")}
        ]
        with run(session, targets.Program(str(alias))):
            pass
        stop = session.wait_for_stop("breakpoint")
        source = stop.frames[0]["source"]
        assert source["path"] == str(alias)
        reference = source["sourceReference"]
        assert reference > 0
        assert (
            "source lookup"
            in session.request("source", {"sourceReference": reference})["content"]
        )
        physical.unlink()
        with pytest.raises(MessageHandlingError, match="Cannot read source"):
            session.request("source", {"sourceReference": reference})
        session.request_continue()


@pytest.mark.parametrize(
    "run,setting",
    [(runners.launch, False)],
    indirect=["run"],
)
def test_unmapped_source_reference_survives_breakpoint_request(
    pyfile, tmp_path, run, setting
):
    @pyfile
    def code_to_debug():
        import debuggee
        import debugpy

        debuggee.setup()
        debugpy.breakpoint()
        print("source lookup")  # @bp

    with debug.Session() as session:
        if setting != ():
            session.config["resolveSymlinks"] = setting
        session.config["pathMappings"] = [
            {"localRoot": "/client", "remoteRoot": str(tmp_path / "other")}
        ]
        with run(session, targets.Program(code_to_debug)):
            pass
        stop = session.wait_for_stop("breakpoint")
        source = stop.frames[0]["source"]
        reference = source["sourceReference"]
        assert reference > 0
        (bp,) = session.request(
            "setBreakpoints",
            {
                "source": source,
                "breakpoints": [{"line": code_to_debug.lines["bp"]}],
            },
        )["breakpoints"]
        assert bp["verified"]
        (frame,) = session.request(
            "stackTrace", {"threadId": stop.thread_id, "levels": 1}
        )["stackFrames"]
        current_source = frame["source"]
        assert current_source["sourceReference"] > 0
        if setting is False:
            assert current_source == source
            assert bp["source"] == source
        assert (
            "source lookup"
            in session.request(
                "source", {"sourceReference": current_source["sourceReference"]}
            )["content"]
        )
        session.set_breakpoints(source["path"], [])
        session.request_continue()


@pytest.mark.parametrize("run", [runners.attach_connect["cli"]])
@pytest.mark.parametrize(
    "linked_source,next_setting",
    [("file", ()), ("directory", False)],
    indirect=["linked_source"],
)
def test_reattach_resets_source_identity(
    pyfile, linked_source, tmp_path, run, next_setting
):
    @pyfile
    def code_to_debug():
        import time
        import debuggee
        import debugpy
        from debuggee import scratchpad

        debuggee.setup()
        debugpy.breakpoint()
        object()  # @first
        scratchpad["exit"] = False
        while not scratchpad["exit"]:
            time.sleep(0.05)
            debugpy.breakpoint()
            object()  # @second

    physical, first = linked_source(code_to_debug)
    kind = "directory" if first.parent.is_symlink() else "file"
    second = make_alias(physical, tmp_path / "second", kind)
    with debug.Session() as session1:
        session1.captured_output = set()
        session1.expected_exit_code = None
        session1.config["resolveSymlinks"] = False
        with run(session1, targets.Program(str(physical))):
            sockets = session1.expected_adapter_sockets.copy()
            exit_code_unavailable = session1.exit_code_unavailable
            session1.set_breakpoints(str(first), [])
        stop = session1.wait_for_stop("breakpoint")
        assert stop.frames[0]["source"]["path"] == str(first)
        session1.disconnect()

    with debug.Session() as session2:
        session2.exit_code_unavailable = exit_code_unavailable
        session2.config.update(session1.config)
        if next_setting == ():
            del session2.config["resolveSymlinks"]
        else:
            session2.config["resolveSymlinks"] = next_setting
        session2.expected_adapter_sockets = sockets
        session2.connect_to_adapter(
            (session2.config["connect"]["host"], session2.config["connect"]["port"])
        )
        with session2.request_attach():
            session2.set_breakpoints(str(second), [])
        stop = session2.wait_for_stop("breakpoint")
        expected = second if next_setting is False else physical
        assert stop.frames[0]["source"]["path"] == str(expected)
        session2.scratchpad["exit"] = True
        session2.request_continue()
    session1.wait_for_exit()
