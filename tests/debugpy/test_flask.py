# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from contextlib import ExitStack
import os
import pytest
import sys

from debugpy.common import sockets
from tests import code, debug, log, net, test_data
from tests import timeline
from tests.debug import runners, targets
from tests.patterns import some

pytestmark = pytest.mark.timeout(120)

DEFAULT_TRACING_BACKEND = "monitoring" if hasattr(sys, "monitoring") else "settrace"

flask_server = net.WebServer(net.get_test_server_port(17000, 17100))


def test_render_template_string_source(pyfile, tracing_backend):
    content = "<p>\u00e9</p>\r\n\r\n{{ missing.value }}\r\n"

    @pyfile
    def driver():
        import sys
        from flask import Flask, render_template_string
        from jinja2.exceptions import UndefinedError
        import debuggee
        import debugpy

        debuggee.setup()
        app = Flask(__name__)
        with app.app_context():
            try:
                render_template_string(sys.argv[1])
            except UndefinedError:
                debugpy.trigger_exception_handler()
            else:
                raise AssertionError("Expected template rendering to fail")

    with debug.Session() as session:
        session.config["jinja"] = True
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        with runners.launch(session, targets.Program(driver, args=[content])):
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})
        stop = session.wait_for_stop("exception")
        frame = stop.frames[0]
        source = frame["source"]
        assert frame["line"] == 3
        assert source["name"] == "<template>" and "path" not in source
        assert session.request("source", {"sourceReference": source["sourceReference"]}) == {
            "content": content, "mimeType": "text/plain"
        }
        session.request_continue()


class paths:
    flask1 = test_data / "flask1"
    app_py = flask1 / "app.py"
    main_py = flask1 / "main.py"
    hello_html = flask1 / "templates" / "hello.html"
    bad_html = flask1 / "templates" / "bad.html"


class lines:
    app_py = code.get_marked_line_numbers(paths.app_py)


@pytest.fixture(params=[runners.launch, runners.attach_connect["cli"]])
def start_flask(request):
    run = request.param
    def start(session, multiprocess=False, app_path=paths.app_py):
        # No clean way to kill Flask server, expect non-zero exit code
        session.expected_exit_code = some.int
        if run.request == "attach":
            session.exit_code_unavailable = (
                "The Flask test app shuts down with os._exit()."
            )

        session.config.env.update(
            {
                "FLASK_APP": app_path,
                "FLASK_ENV": "development",
                "FLASK_DEBUG": "1" if multiprocess else "0",
            }
        )
        if sys.platform != "win32":
            locale = "en_US.utf8" if sys.platform.startswith("linux") else "en_US.UTF-8"
            session.config.env.update({"LC_ALL": locale, "LANG": locale})

        session.config.update({"jinja": True, "subProcess": multiprocess})

        args = ["run", "--no-debugger", "--with-threads"]
        if multiprocess:
            args += ["--reload"]
        else:
            args += ["--no-reload"]
        args += ["--port", str(flask_server.port)]

        if multiprocess and run.request == "attach":
            # For multiproc attach, we need to use a helper stub to import debuggee
            # before running Flask; otherwise, we will get the connection only from
            # the subprocess, not from the Flask server process.
            target = targets.Program(paths.main_py, args=args)
        else:
            target = targets.Module(name="flask", args=args)

        return run(session, target, cwd=app_path.dirpath())

    return start


@pytest.mark.parametrize("bp_target", ["code", "template"])
def test_flask_breakpoint_no_multiproc(start_flask, bp_target):
    bp_file, bp_line, bp_name = {
        "code": (paths.app_py, lines.app_py["bphome"], "home"),
        "template": (paths.hello_html, 8, "template"),
    }[bp_target]
    bp_var_content = "Flask-Jinja-Test"

    with debug.Session() as session:
        with start_flask(session):
            breakpoints = session.set_breakpoints(bp_file, [bp_line])
            for bp in breakpoints:
                # They'll be verified later on for templates.
                assert bp["verified"] == (bp_target == "code")
                if bp_target == "template":
                    assert bp["message"] == (
                        "Waiting for template to be loaded to verify breakpoint."
                    )
                else:
                    assert "message" not in bp

        with flask_server:
            home_request = flask_server.get("/")

            if bp_target == "template":
                breakpoint_body = session.wait_for_next_event("breakpoint")
                assert breakpoint_body == {
                    "reason": "changed",
                    "breakpoint": {
                        "id": breakpoints[0]["id"],
                        "source": breakpoints[0]["source"],
                        "line": bp_line,
                        "verified": True,
                    },
                }

            session.wait_for_stop(
                "breakpoint",
                expected_frames=[
                    some.dap.frame(some.dap.source(bp_file), name=bp_name, line=bp_line)
                ],
            )

            var_content = session.get_variable("content")
            assert var_content == some.dict.containing(
                {
                    "name": "content",
                    "type": "str",
                    "value": repr(bp_var_content),
                    "presentationHint": {"attributes": ["rawString"]},
                    "evaluateName": "content",
                    "variablesReference": 0,
                }
            )

            session.request_continue()
            assert bp_var_content in home_request.response_text()


def test_flask_template_exception_no_multiproc(start_flask):
    with debug.Session() as session:
        with start_flask(session):
            session.request(
                "setExceptionBreakpoints", {"filters": ["raised", "uncaught"]}
            )

        with flask_server:
            flask_server.get("/badtemplate")
            stop = session.wait_for_stop(
                "exception",
                expected_frames=[
                    some.dap.frame(
                        some.dap.source(paths.bad_html),
                        name=some.str,  # varies depending on Jinja version
                        line=8,
                    )
                ],
            )

            exception_info = session.request(
                "exceptionInfo", {"threadId": stop.thread_id}
            )
            assert exception_info == some.dict.containing(
                {
                    "exceptionId": some.str.ending_with("TemplateSyntaxError"),
                    "breakMode": "always",
                    "description": some.str.containing("doesnotexist"),
                    "details": some.dict.containing(
                        {
                            "message": some.str.containing("doesnotexist"),
                            "typeName": some.str.ending_with("TemplateSyntaxError"),
                        }
                    ),
                }
            )

            # Exception gets reported again as it is re-raised in every frame between
            # the template and app.py. The number of frames is a Flask implementation
            # detail, and varies between versions, so we keep iterating until we see
            # it reported in app.py.
            # On Python < 3.12 (settrace engine), site-packages frames are not traced
            # when no breakpoints are set there, so the exception only appears in user
            # code once (in bad_template above). Skip the multi-stop loop there.
            if hasattr(sys, "monitoring"):
                while True:
                    log.info("Exception propagating to next frame...")
                    session.request_continue()
                    stop = session.wait_for_stop("exception")
                    if stop.frames[0] == some.dap.frame(paths.app_py, line=some.int):
                        break

            # Let the request finish processing and respond with HTTP 500.
            # Exception may keep propagating through Flask internals, generating
            # additional stops that we don't need to observe.
            session.ignore_unobserved.append(timeline.Event("stopped"))
            session.request_continue()


@pytest.mark.parametrize("exc_type", ["handled", "unhandled"])
def test_flask_exception_no_multiproc(start_flask, exc_type):
    exc_line = lines.app_py["exc_" + exc_type]

    with debug.Session() as session:
        with start_flask(session):
            session.request(
                "setExceptionBreakpoints", {"filters": ["raised", "uncaught"]}
            )

        with flask_server:
            flask_server.get("/" + exc_type)
            stopped = session.wait_for_stop(
                "exception",
                expected_frames=[
                    some.dap.frame(
                        some.dap.source(paths.app_py),
                        line=exc_line,
                        name="bad_route_" + exc_type,
                    )
                ],
            ).body

            assert stopped == some.dict.containing(
                {
                    "reason": "exception",
                    "text": some.str.ending_with("ArithmeticError"),
                    "description": "Hello",
                }
            )

            exception_info = session.request(
                "exceptionInfo", {"threadId": stopped["threadId"]}
            )

            assert exception_info == {
                "exceptionId": some.str.ending_with("ArithmeticError"),
                "breakMode": "always",
                "description": "Hello",
                "details": {
                    "message": "Hello",
                    "typeName": some.str.ending_with("ArithmeticError"),
                    "source": some.path(paths.app_py),
                    "stackTrace": some.str,
                },
            }

            # Exception may keep propagating through Flask internals, generating
            # additional stops that we don't need to observe.
            session.ignore_unobserved.append(timeline.Event("stopped"))
            session.request_continue()


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_flask_user_unhandled_ignores_handled_exceptions(
    pyfile, tmpdir, run, tracing_backend
):
    (tmpdir / "normal.html").write("{{ missing }}{{ value }}")

    @pyfile
    def code_to_debug():
        import sys
        from flask import Flask, render_template
        import debuggee

        debuggee.setup()
        app = Flask(__name__, template_folder=sys.argv[1])
        app.config.update(TESTING=False, DEBUG=False, PROPAGATE_EXCEPTIONS=False)

        @app.route("/handled")
        def handled():
            try:
                raise ArithmeticError("caught in user code")
            except ArithmeticError:
                pass
            return render_template("normal.html", value="ok")

        client = app.test_client()
        response = client.get("/handled")
        assert response.status_code == 200 and response.data == b"ok"  # @handled

    with debug.Session() as session:
        session.config.update({"jinja": True, "justMyCode": True})
        with run(session, targets.Program(code_to_debug, args=[str(tmpdir)])):
            session.set_breakpoints(code_to_debug, ["handled"])
            session.request("setExceptionBreakpoints", {"filters": ["userUnhandled"]})
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="handled")]
        )
        session.request_continue()


@pytest.mark.parametrize(
    "start_flask,tracing_backend",
    [
        (runners.launch, DEFAULT_TRACING_BACKEND),
        (runners.attach_connect["cli"], DEFAULT_TRACING_BACKEND),
    ]
    + ([(runners.launch, "settrace")] if hasattr(sys, "monitoring") else []),
    indirect=["start_flask", "tracing_backend"],
)
def test_flask_reloader_replaces_child(start_flask, tmpdir, tracing_backend):
    app_dir = tmpdir / "app"
    paths.flask1.copy(app_dir)
    app_path = app_dir / "app.py"
    template_path = app_dir / "templates" / "hello.html"
    original = app_path.read()
    app_path.write(original.replace("Flask-Jinja-Test", "Flask-Jinja-Test-0"))
    pids = []

    with debug.Session() as parent:
        with start_flask(parent, multiprocess=True, app_path=app_path):
            pass

        for generation in range(2):
            with parent.wait_for_next_subprocess() as child:
                assert child.config["subProcessId"] not in pids
                parent.proceed()
                with child.start():
                    code_bp = child.set_breakpoints(app_path, [lines.app_py["bphome"]])[0]
                    template_bp = child.set_breakpoints(template_path, [8])[0]
                    assert code_bp["verified"] and not template_bp["verified"]

                net.wait_until_port_is_listening(
                    flask_server.port, interval=0.1, max_attempts=100
                )
                request = flask_server.get("/")
                stop = child.wait_for_stop(
                    "breakpoint",
                    expected_frames=[some.dap.frame(app_path, line=lines.app_py["bphome"])],
                )
                assert stop.body["hitBreakpointIds"] == [code_bp["id"]]
                pid = int(child.request(
                    "evaluate", {"frameId": stop.frame_id, "expression": "os.getpid()"}
                )["result"])
                assert pid == child.config["subProcessId"] and pid not in pids
                pids.append(pid)
                expected = f"Flask-Jinja-Test-{generation}"
                assert child.get_variable("content")["value"] == repr(expected)
                child.request_continue()

                child.wait_for_next_event("breakpoint", {
                    "reason": "changed",
                    "breakpoint": {
                        "id": template_bp["id"],
                        "source": template_bp["source"],
                        "line": 8,
                        "verified": True,
                    },
                })
                stop = child.wait_for_stop(
                    "breakpoint",
                    expected_frames=[some.dap.frame(template_path, line=8, name="template")],
                )
                assert stop.body["hitBreakpointIds"] == [template_bp["id"]]
                assert child.get_variable("content")["value"] == repr(expected)
                child.request_continue()
                response = request.wait_for_response(timeout=30)
                assert response.status_code == 200 and expected in response.text

                if generation == 0:
                    # A distinct timestamp also invalidates timestamp-based .pyc files.
                    changed = app_path.mtime() + 2
                    app_path.write(original.replace("Flask-Jinja-Test", "Flask-Jinja-Test-1"))
                    os.utime(str(app_path), (changed, changed))
                else:
                    flask_server.get("/exit", log_errors=False)
    assert len(set(pids)) == 2


def test_flask_breakpoint_multiproc(start_flask):
    bp_line = lines.app_py["bphome"]
    bp_var_content = "Flask-Jinja-Test"

    with debug.Session() as parent_session:
        with start_flask(parent_session, multiprocess=True):
            parent_session.set_breakpoints(paths.app_py, [bp_line])

        with parent_session.wait_for_next_subprocess() as child_session:
            with child_session.start():
                child_session.set_breakpoints(paths.app_py, [bp_line])

            with flask_server:
                home_request = flask_server.get("/")
                child_session.wait_for_stop(
                    "breakpoint",
                    expected_frames=[
                        some.dap.frame(
                            some.dap.source(paths.app_py), line=bp_line, name="home"
                        )
                    ],
                )

                var_content = child_session.get_variable("content")
                assert var_content == some.dict.containing(
                    {
                        "name": "content",
                        "type": "str",
                        "value": repr(bp_var_content),
                        "presentationHint": {"attributes": ["rawString"]},
                        "evaluateName": "content",
                        "variablesReference": 0,
                    }
                )

                child_session.request_continue()
                assert bp_var_content in home_request.response_text()


@pytest.mark.parametrize("ephemeral", [False, True])
def test_flask_reloader_reuses_api_listener(pyfile, tracing_backend, ephemeral):
    @pyfile
    def unrelated_child():
        import debugpy
        import sys

        try:
            debugpy.listen(("127.0.0.1", int(sys.argv[1])))
        except RuntimeError as exc:
            assert "already has a debug adapter" in str(exc)
        else:
            raise AssertionError("Unrelated subprocess reused the listener")

    @pyfile
    def app_script():
        import os
        import subprocess
        import sys

        import debugpy
        from debuggee import backchannel
        from flask import Flask
        from werkzeug.serving import BaseWSGIServer

        app = Flask(__name__)

        @app.get("/")
        def index():
            debugpy.breakpoint()
            return "RELOADER_SERVED"  # @route

        @app.get("/exit")
        def shutdown():
            os._exit(0)

        child = os.environ.get("WERKZEUG_RUN_MAIN") == "true"
        requested = ("127.0.0.1", int(sys.argv[1]))

        def assert_duplicate(endpoint, **kwargs):
            try:
                debugpy.listen(endpoint, **kwargs)
            except RuntimeError as exc:
                assert "already has a debug adapter" in str(exc)
            else:
                raise AssertionError("Independent listen call unexpectedly succeeded")

        assert debugpy.get_debugger_endpoint() is None
        if child:
            assert_duplicate((requested[0], 1))
            assert_duplicate(requested, in_process_debug_adapter=True)
        endpoint = debugpy.listen(requested)
        assert_duplicate(requested)
        assert debugpy.get_debugger_endpoint() == endpoint

        if child:
            assert endpoint == ("127.0.0.1", int(os.environ["TEST_CLIENT_PORT"]))
        else:
            os.environ["TEST_CLIENT_PORT"] = str(endpoint[1])
            debugpy.wait_for_client()
            subprocess.run(
                [sys.executable, sys.argv[2], sys.argv[1]],
                env=dict(os.environ, WERKZEUG_RUN_MAIN="true"),
                check=True,
            )

            # Werkzeug binds before starting the reloader and keeps the socket
            # open across reloads. Report its actual port without a probe bind.
            log_startup = BaseWSGIServer.log_startup

            def report_http_port(server):
                log_startup(server)
                backchannel.send(server.port)

            BaseWSGIServer.log_startup = report_http_port
        app.run(
            host="127.0.0.1",
            port=0,
            use_reloader=True,
            reloader_type="stat",
        )

    def loopback_port():
        with sockets.create_server("127.0.0.1") as listener:
            return sockets.get_address(listener)[1]

    port = 0 if ephemeral else loopback_port()
    with debug.Session() as parent, ExitStack() as children:
        parent.exit_code_unavailable = "The test uses socket attach."
        http_endpoint = parent.open_backchannel(timeout=30)
        parent.expect_server_socket()
        parent.spawn_debuggee([app_script, str(port), unrelated_child])
        host, port = parent.wait_for_adapter_socket()
        parent.config["connect"] = {"host": host, "port": port}
        parent.connect_to_adapter((host, port))
        with parent.request_attach():
            pass
        unrelated = children.enter_context(parent.wait_for_next_subprocess())
        parent.proceed()
        unrelated.expected_exit_code = None
        with unrelated.start():
            pass

        http = net.WebServer(http_endpoint.receive())
        pids = {unrelated.config["subProcessId"]}
        for generation in range(2):
            with parent.wait_for_next_subprocess() as child:
                pid = child.config["subProcessId"]
                assert pid not in pids
                pids.add(pid)
                parent.proceed()
                with child.start():
                    pass
                request = http.get("/")
                stopped = timeline.Event("stopped")
                assert (
                    child.timeline.wait_for_next(stopped | timeline.Event("terminated"))
                    == stopped
                ), parent.captured_stderr("utf-8")
                stop = child.wait_for_stop("breakpoint")
                frame = stop.frames[0]
                assert frame["line"] == app_script.lines["route"]
                assert frame["name"] == "index"
                result = child.request(
                    "evaluate", {"frameId": stop.frame_id, "expression": "os.getpid()"}
                )
                assert int(result["result"]) == pid
                child.request_continue()
                response = request.wait_for_response(timeout=15)
                assert response.status_code == 200
                assert response.text == f"RELOADER_SERVED{generation or ''}"
                if generation == 0:
                    changed = app_script.mtime() + 2
                    app_script.write(
                        app_script.read().replace("RELOADER_SERVED", "RELOADER_SERVED1")
                    )
                    os.utime(str(app_script), (changed, changed))
                else:
                    http.get("/exit", log_errors=False)
