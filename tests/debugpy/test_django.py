# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import sys

import pytest

from tests import code, debug, log, net, test_data, timeline
from tests.debug import runners, targets
from tests.patterns import some

DJANGO_STARTUP_TIMEOUT = 60
DJANGO_RESPONSE_TIMEOUT = 30
DJANGO_TEST_TIMEOUT = 180
DEFAULT_TRACING_BACKEND = "monitoring" if hasattr(sys, "monitoring") else "settrace"

pytestmark = pytest.mark.timeout(DJANGO_TEST_TIMEOUT)


def test_anonymous_template_sources(pyfile, tracing_backend):
    texts = ["\u00e9\r\n\r\n{% bad_one %}\r\n", "\u00f8\n\n{% bad_two %}\n"]

    @pyfile
    def driver():
        import sys
        from django.template import Engine, Template, TemplateSyntaxError
        import debuggee

        debuggee.setup()
        engine = Engine(debug=True)
        # Keep the first failed compilation alive while the second one runs.
        failures = []
        for text in sys.argv[1:]:
            try:
                Template(text, engine=engine)
            except TemplateSyntaxError as exc:
                failures.append(exc)
        assert len(failures) == 2

    with debug.Session() as session:
        session.config["django"] = True
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        with runners.attach_connect["cli"](session, targets.Program(driver, args=texts)):
            session.request("setExceptionBreakpoints", {"filters": ["raised"]})
        references = []
        for content in texts:
            stop = session.wait_for_stop("exception")
            if references and tracing_backend == "monitoring" and stop.frames[0]["name"] == "<module>":
                # Monitoring can also stop as the first exception reaches user code.
                info = session.request("exceptionInfo", {"threadId": stop.thread_id})
                assert "bad_one" in info["description"]
                session.request_continue()
                stop = session.wait_for_stop("exception")
            frame = stop.frames[0]
            assert frame["name"] == "Django TemplateSyntaxError"
            assert frame["line"] == 3
            source = frame["source"]
            assert source["name"] == "<unknown source>" and "path" not in source
            reference = source["sourceReference"]
            assert reference > 0
            references.append(reference)
            assert session.request("source", {"sourceReference": reference}) == {
                "content": content, "mimeType": "text/plain"
            }
            if len(references) == 2:
                assert references[0] != references[1]
                assert session.request("source", {"sourceReference": references[0]}) == {
                    "content": texts[0], "mimeType": "text/plain"
                }
                session.request("setExceptionBreakpoints", {"filters": []})
            session.request_continue()


def test_removed_template_source(pyfile, tmpdir, tracing_backend):
    path = tmpdir / "report.html"
    content = "<p>\u00e9</p>\n\n{{ value }}\n"
    path.write(content.encode("utf-8"), mode="wb")

    @pyfile
    def driver():
        import sys
        from pathlib import Path
        from django.template import Context, Engine
        import debuggee

        debuggee.setup()
        path = Path(sys.argv[1])
        template = Engine(dirs=[str(path.parent)]).get_template(path.name)
        path.unlink()
        assert "rendered" in template.render(Context({"value": "rendered"}))

    with debug.Session() as session:
        session.config["django"] = True
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        with runners.launch(session, targets.Program(driver, args=[path])):
            (bp,) = session.set_breakpoints(path, [3])
        session.wait_for_next_event(
            "breakpoint",
            {"reason": "changed", "breakpoint": some.dict.containing({"id": bp["id"], "verified": True})},
        )
        stop = session.wait_for_stop("breakpoint")
        source = stop.frames[0]["source"]
        assert session.request("source", {"sourceReference": source["sourceReference"]}) == {
            "content": content, "mimeType": "text/html"
        }
        session.request_continue()


class DjangoServer:
    def __init__(self):
        self.backchannel = None
        self.server = None

    def expect_endpoint_from(self, backchannel):
        assert self.backchannel is None
        self.backchannel = backchannel

    def __enter__(self):
        assert self.backchannel is not None
        endpoint = self.backchannel.receive()
        assert endpoint == some.dict.containing(
            {"host": some.str, "port": some.int, "pid": some.int}
        )
        assert endpoint["port"] > 0

        log.info(
            "Django server bound to {0}:{1} in PID {2}.",
            endpoint["host"],
            endpoint["port"],
            endpoint["pid"],
        )
        self.server = net.WebServer(endpoint["port"])
        return self.server.__enter__()

    def __exit__(self, exc_type, exc_value, traceback):
        assert self.server is not None
        return self.server.__exit__(exc_type, exc_value, traceback)


@pytest.fixture
def django_server():
    return DjangoServer()


class paths:
    django1 = test_data / "django1"
    app_py = django1 / "app.py"
    hello_html = django1 / "templates" / "hello.html"
    bad_html = django1 / "templates" / "bad.html"


class lines:
    app_py = code.get_marked_line_numbers(paths.app_py)


@pytest.fixture(params=[runners.launch, runners.attach_connect["cli"]])
def start_django(request, django_server):
    run = request.param

    def start(session, multiprocess=False):
        # No clean way to kill Django server, expect non-zero exit code
        session.expected_exit_code = some.int
        if run.request == "attach":
            session.exit_code_unavailable = (
                "The Django test app shuts down with os._exit()."
            )
        django_server.expect_endpoint_from(
            session.open_backchannel(timeout=DJANGO_STARTUP_TIMEOUT)
        )

        session.config.update({"django": True, "subProcess": bool(multiprocess)})

        args = ["runserver"]
        if not multiprocess:
            args += ["--noreload"]
        args += ["--", "0"]

        return run(session, targets.Program(paths.app_py, args=args), cwd=paths.django1)

    return start


@pytest.mark.parametrize(
    "start_django,tracing_backend,bp_target",
    [
        (runners.launch, DEFAULT_TRACING_BACKEND, "code"),
        (runners.launch, DEFAULT_TRACING_BACKEND, "template"),
        (runners.attach_connect["cli"], DEFAULT_TRACING_BACKEND, "code"),
        (runners.attach_connect["cli"], DEFAULT_TRACING_BACKEND, "template"),
        (runners.launch, DEFAULT_TRACING_BACKEND, "duplicate-template"),
    ]
    + (
        [(runners.launch, "settrace", "duplicate-template")]
        if hasattr(sys, "monitoring")
        else []
    ),
    indirect=["start_django", "tracing_backend"],
)
def test_django_breakpoint_no_multiproc(
    start_django, django_server, tracing_backend, bp_target
):
    duplicate = bp_target == "duplicate-template"
    if duplicate:
        bp_target = "template"
    bp_file, bp_line, bp_name = {
        "code": (paths.app_py, lines.app_py["bphome"], "home"),
        "template": (paths.hello_html, 8, "Django Template"),
    }[bp_target]
    bp_var_content = "Django-Django-Test"

    with debug.Session() as session:
        with start_django(session):
            breakpoints = session.set_breakpoints(
                bp_file, [bp_line] * (2 if duplicate else 1)
            )
            assert len(breakpoints) == (2 if duplicate else 1)
            for bp in breakpoints:
                # They'll be verified later on for templates.
                assert bp["verified"] == (bp_target == "code")
                if bp_target == "template":
                    assert bp["message"] == (
                        "Waiting for template to be loaded to verify breakpoint."
                    )
                else:
                    assert "message" not in bp

        with django_server as server:
            home_request = server.get("/home")

            if bp_target == "template":
                registrations = {bp["id"]: bp for bp in breakpoints}
                for bp_id, original in registrations.items():
                    body = session.wait_for_next_event(
                        "breakpoint",
                        some.dict.containing({
                            "breakpoint": some.dict.containing({"id": bp_id}),
                        }),
                    )
                    assert body == {
                        "reason": "changed",
                        "breakpoint": {
                            "id": bp_id,
                            "source": original["source"],
                            "line": bp_line,
                            "verified": True,
                        },
                    }

            stop = session.wait_for_stop(
                "breakpoint",
                expected_frames=[
                    some.dap.frame(some.dap.source(bp_file), line=bp_line, name=bp_name)
                ],
            )
            if bp_target == "template":
                ids = stop.body.get("hitBreakpointIds", [])
                assert ids
                assert len(ids) == len(set(ids))
                assert set(ids) <= registrations.keys()
                assert len(session.all_occurrences_of(
                    timeline.Event("breakpoint")
                )) == len(registrations)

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

            session.set_breakpoints(bp_file, [])
            session.request_continue()
            continued = session.wait_for_next_event("continued")
            assert continued == some.dict.containing({"allThreadsContinued": True})
            assert bp_var_content in home_request.response_text(
                timeout=DJANGO_RESPONSE_TIMEOUT
            )


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_django_inheritance_and_include_scopes(
    pyfile, tmpdir, run, tracing_backend
):
    parent = tmpdir / "base.html"
    child = tmpdir / "child.html"
    included = tmpdir / "included.html"
    parent.write("{{ value }}\n{% block body %}{% endblock %}\n{{ value }}")
    child.write(
        '{% extends "base.html" %}\n'
        "{% block body %}\n"
        "{% with value=inner %}\n"
        "{{ value }}\n"
        "{% for item in items %}\n"
        "{{ item.name }}\n"
        '{% include "included.html" with value=item.name only %}\n'
        "{% endfor %}\n"
        "{% endwith %}\n"
        "{{ value }}\n"
        "{% endblock %}\n"
    )
    included.write("{{ value }}\n{{ outer|default:'isolated' }}")

    @pyfile
    def code_to_debug():
        import sys
        from django.template import Context, Engine
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        engine = Engine(dirs=[sys.argv[1]])
        templates = {
            name: engine.get_template(name)
            for name in ("base.html", "included.html", "child.html")
        }
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        result = templates["child.html"].render(Context({
            "value": "outer",
            "inner": "inner",
            "outer": "secret",
            "items": [
                {"name": "one", "details": {"rank": 1}},
                {"name": "two", "details": {"rank": 2}},
            ],
        }))
        assert "one\nisolated" in result and "two\nisolated" in result
        assert result.count("outer") == 3
        assert "secret" not in result
        backchannel.send("rendered")

    expected = [
        (parent, 1, "outer", None),
        (child, 4, "inner", None),
        (child, 6, "inner", 1),
        (included, 1, "one", None),
        (child, 6, "inner", 2),
        (included, 1, "two", None),
        (child, 10, "outer", None),
        (parent, 3, "outer", None),
    ]
    with debug.Session() as session:
        session.config["django"] = True
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug, args=[str(tmpdir)])):
            pass
        assert backchannel.receive() == "ready"
        for path, locations in ((parent, [1, 3]), (child, [4, 6, 10]), (included, [1])):
            assert all(bp["verified"] for bp in session.set_breakpoints(path, locations))
        backchannel.send("render")
        for path, line, value, rank in expected:
            stop = session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(path, line=line, name="Django Template")],
            )
            variables = session.get_variables(frame_id=stop.frame_id)
            assert variables["value"]["value"] == repr(value)
            assert session.request(
                "evaluate", {"frameId": stop.frame_id, "expression": "value"}
            )["result"] == repr(value)
            if path == included:
                assert "outer" not in variables and "items" not in variables
            if rank is not None:
                item = variables["item"]
                children = session.request(
                    "variables", {"variablesReference": item["variablesReference"]}
                )["variables"]
                details = next(v for v in children if v["name"] == "'details'")
                nested = session.request(
                    "variables", {"variablesReference": details["variablesReference"]}
                )["variables"]
                assert any(v["name"] == "'rank'" and v["value"] == str(rank) for v in nested)
                assert session.request(
                    "evaluate",
                    {"frameId": stop.frame_id, "expression": "item['details']['rank']"},
                )["result"] == str(rank)
            session.request_continue()
        assert backchannel.receive() == "rendered"


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_django_user_unhandled_ignores_handled_exceptions(
    pyfile, tmpdir, run, tracing_backend
):
    (tmpdir / "normal.html").write("{{ missing }}{{ value }}")

    @pyfile
    def code_to_debug():
        import sys
        import django
        from django.conf import settings
        from django.http import HttpResponse
        from django.template import Context, Engine
        from django.test import Client
        from django.urls import path
        import debuggee

        debuggee.setup()
        settings.configure(
            SECRET_KEY="test",
            ROOT_URLCONF=__name__,
            ALLOWED_HOSTS=["testserver"],
            MIDDLEWARE=[],
        )
        django.setup()
        engine = Engine(dirs=[sys.argv[1]])

        def handled(request):
            try:
                raise ArithmeticError("caught in user code")
            except ArithmeticError:
                pass
            return HttpResponse(
                engine.get_template("normal.html").render(Context({"value": "ok"}))
            )

        urlpatterns = [path("handled", handled)]  # noqa: F841
        client = Client(raise_request_exception=False)
        response = client.get("/handled")
        assert response.status_code == 200 and response.content == b"ok"  # @handled

    with debug.Session() as session:
        session.config.update({"django": True, "justMyCode": True})
        with run(session, targets.Program(code_to_debug, args=[str(tmpdir)])):
            session.set_breakpoints(code_to_debug, ["handled"])
            session.request("setExceptionBreakpoints", {"filters": ["userUnhandled"]})
        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="handled")]
        )
        session.request_continue()


@pytest.mark.parametrize(
    "run,load_time",
    [
        (runners.launch, "before-request"),
        (runners.launch, "after-request"),
        (runners.attach_connect["cli"], "before-request"),
        (runners.attach_connect["cli"], "after-request"),
        (runners.attach_connect["api"], "before-activation"),
    ],
)
def test_django_template_executable_lines(pyfile, tmpdir, run, load_time):
    template_path = tmpdir / "template.html"
    template_path.write(
        "<h1>Static markup</h1>\n"
        "\n"
        "{# inline comment #}\n"
        "{% comment %}\n"
        "{{ ignored }}\n"
        "{% endcomment %}\n"
        "{% if enabled %}\n"
        "{{ value }}\n"
        "{% endif %}\n"
    )

    @pyfile
    def code_to_debug():
        import sys
        from pathlib import Path

        from django.template import Context, Engine, Origin, Template
        import debuggee
        from debuggee import backchannel

        path, load_time = sys.argv[1:]
        engine = Engine()

        def load():
            return Template(
                Path(path).read_text(), origin=Origin(path), engine=engine
            )

        if load_time == "before-activation":
            template = load()
        debuggee.setup()
        if load_time == "before-request":
            template = load()
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        if load_time == "after-request":
            template = load()
        result = template.render(Context({"enabled": True, "value": "Hello Django"}))
        assert "Hello Django" in result
        backchannel.send("rendered")

    requested_lines = list(range(1, 10)) + [99]
    with debug.Session() as session:
        session.config["django"] = True
        backchannel = session.open_backchannel()
        with run(
            session,
            targets.Program(code_to_debug, args=[str(template_path), load_time]),
        ):
            pass
        assert backchannel.receive() == "ready"
        breakpoints = session.set_breakpoints(template_path, requested_lines)
        pending = load_time != "before-request"
        for bp, line in zip(breakpoints, requested_lines):
            assert bp["line"] == line
            assert bp["verified"] is (not pending and line in (7, 8))
            assert bp.get("message") == (
                "Waiting for template to be loaded to verify breakpoint."
                if pending else
                None if line in (7, 8) else
                "No executable code at this template line."
            )

        backchannel.send("render")
        if pending:
            for bp, line in zip(breakpoints, requested_lines):
                expected = {
                    "id": bp["id"],
                    "source": bp["source"],
                    "line": line,
                    "verified": line in (7, 8),
                }
                if line not in (7, 8):
                    expected["message"] = "No executable code at this template line."
                session.wait_for_next_event(
                    "breakpoint", {"reason": "changed", "breakpoint": expected}
                )

        for line in (7, 8):
            stop = session.wait_for_stop(
                "breakpoint",
                expected_frames=[
                    some.dap.frame(
                        some.dap.source(template_path), line=line, name="Django Template"
                    )
                ],
            )
            assert stop.body["hitBreakpointIds"] == [breakpoints[line - 1]["id"]]
            session.request_continue()
        assert backchannel.receive() == "rendered"


@pytest.mark.parametrize(
    "run,load_time,inherited",
    [
        (runners.attach_connect["api"], "before-activation", False),
        (runners.launch, "before-request", True),
    ],
)
def test_django_standalone_partial_breakpoints(
    pyfile, tmpdir, run, load_time, inherited
):
    from django.template import base

    if not hasattr(base, "PartialTemplate"):
        pytest.skip("Django template partials are unavailable")
    template_path = tmpdir / "parts.html"
    template_path.write(
        ('{% extends "base.html" %}\n' if inherited else "<h1>Static</h1>\n")
        + "{% partialdef greeting %}\n"
        "{{ value }}\n"
        "{% endpartialdef %}\n"
        "{% partialdef sibling %}\n"
        "{{ other }}\n"
        "{% endpartialdef %}\n"
    )
    (tmpdir / "base.html").write("base")

    @pyfile
    def code_to_debug():
        import sys
        from pathlib import Path

        from django.template import Context, Engine
        import debuggee
        from debuggee import backchannel

        path, load_time = sys.argv[1:]
        engine = Engine(dirs=[str(Path(path).parent)])

        def load():
            return {
                name: engine.get_template("parts.html#" + name)
                for name in ("greeting", "sibling")
            }

        if load_time == "before-activation":
            partials = load()
        debuggee.setup()
        if load_time == "before-request":
            partials = load()
        backchannel.send("ready")
        for name in ("greeting", "sibling"):
            assert backchannel.receive() == name
            result = partials[name].render(
                Context({"value": "Hello Django", "other": "Sibling Django"})
            )
            assert result.strip() == {
                "greeting": "Hello Django", "sibling": "Sibling Django"
            }[name]
            backchannel.send("rendered")

    requested_lines = [3, 6, 4, 7, 99]
    pending_message = "Waiting for template to be loaded to verify breakpoint."
    pending = load_time == "before-activation"
    with debug.Session() as session:
        session.config["django"] = True
        backchannel = session.open_backchannel()
        with run(
            session,
            targets.Program(code_to_debug, args=[str(template_path), load_time]),
        ):
            pass
        assert backchannel.receive() == "ready"

        for index, (name, line) in enumerate((("greeting", 3), ("sibling", 6))):
            breakpoints = session.set_breakpoints(template_path, requested_lines)
            for bp in breakpoints:
                known = bp["line"] == 3 and index > 0
                assert bp["verified"] is (
                    known or (not pending and bp["line"] in (3, 6))
                )
                assert bp.get("message") == (
                    None if bp["verified"] else
                    pending_message if pending else
                    "No executable code at this template line."
                )
            backchannel.send(name)
            if pending:
                bp = breakpoints[index]
                session.wait_for_next_event(
                    "breakpoint",
                    {
                        "reason": "changed",
                        "breakpoint": {
                            "id": bp["id"], "source": bp["source"],
                            "line": line, "verified": True,
                        },
                    },
                )
            stop = session.wait_for_stop(
                "breakpoint",
                expected_frames=[
                    some.dap.frame(
                        some.dap.source(template_path), line=line, name="Django Template"
                    )
                ],
            )
            assert stop.body["hitBreakpointIds"] == [breakpoints[index]["id"]]
            session.request_continue()
            assert backchannel.receive() == "rendered"


def test_django_template_exception_no_multiproc(start_django, django_server):
    with debug.Session() as session:
        with start_django(session):
            session.request(
                "setExceptionBreakpoints", {"filters": ["raised", "uncaught"]}
            )

        with django_server as server:
            server.get("/badtemplate", log_errors=False)
            stop = session.wait_for_stop(
                "exception",
                expected_frames=[
                    some.dap.frame(
                        some.dap.source(paths.bad_html),
                        line=8,
                        name="Django TemplateSyntaxError",
                    )
                ],
            )

            # Will stop once in the plugin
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

            session.request_continue()

            # The second stop requires PY_UNWIND (user-uncaught detection),
            # which is only available in sys.monitoring (Python 3.12+).
            # On Python 3.10 (settrace), the exception is caught by Django's
            # WSGI handler so no PY_UNWIND fires and no second stop occurs.
            if hasattr(sys, "monitoring"):
                log.info("Exception will be reported again in {0}", paths.app_py)
                session.wait_for_stop("exception")
                session.request_continue()


@pytest.mark.parametrize(
    "run,load_time",
    [
        (runners.launch, "before-request"),
        (runners.launch, "after-request"),
        (runners.attach_connect["api"], "before-activation"),
    ],
)
def test_custom_django_node_runtime_confirmation(pyfile, tmpdir, run, load_time):
    path = tmpdir / "template.html"
    path.write("{% bypassing %}\n{% delegating %}")

    @pyfile
    def code_to_debug():
        import sys
        from pathlib import Path
        from django.template import Context, Engine, Library, Origin, Template
        from django.template.base import Node
        import debuggee
        from debuggee import backchannel

        class CustomTemplate(Template):
            def __eq__(self, other):
                return self is other

        class DelegatingNode(Node):
            def __eq__(self, other):
                return self is other

            def render_annotated(self, context):
                return super().render_annotated(context)

            def render(self, context):
                return context["value"]

        class BypassingNode(DelegatingNode):
            def render_annotated(self, context):
                return self.render(context)

        library = Library()
        library.tag("delegating", lambda parser, token: DelegatingNode())
        library.tag("bypassing", lambda parser, token: BypassingNode())
        engine = Engine()
        engine.template_builtins.append(library)
        path, load_time = sys.argv[1:]

        def load():
            return CustomTemplate(Path(path).read_text(), origin=Origin(path), engine=engine)

        if load_time == "before-activation":
            template = load()
        debuggee.setup()
        if load_time == "before-request":
            template = load()
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        if load_time == "after-request":
            template = load()
        assert template.render(Context({"value": "hello"})) == "hello\nhello"
        backchannel.send("rendered")

    with debug.Session() as session:
        session.config["django"] = True
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug, args=[str(path), load_time])):
            pass
        assert backchannel.receive() == "ready"
        bps = session.set_breakpoints(path, [1, 2])
        assert not any(bp["verified"] for bp in bps)
        backchannel.send("render")
        if load_time != "before-request":
            for bp in bps:
                session.wait_for_next_event(
                    "breakpoint",
                    {
                        "reason": "changed",
                        "breakpoint": {
                            **bp,
                            "message": "No executable code at this template line.",
                        },
                    },
                )
        expected = {**bps[1], "verified": True}
        expected.pop("message", None)
        session.wait_for_next_event(
            "breakpoint", {"reason": "changed", "breakpoint": expected}
        )
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(path, line=2, name="Django Template")],
        )
        assert stop.body["hitBreakpointIds"] == [bps[1]["id"]]
        assert session.get_variable("value")["value"] == repr("hello")
        session.request_continue()
        assert backchannel.receive() == "rendered"


@pytest.mark.parametrize("exc_type", ["handled", "unhandled"])
def test_django_exception_no_multiproc(start_django, django_server, exc_type):
    exc_line = lines.app_py["exc_" + exc_type]

    with debug.Session() as session:
        with start_django(session):
            session.request(
                "setExceptionBreakpoints", {"filters": ["raised", "uncaught"]}
            )

        with django_server as server:
            server.get("/" + exc_type)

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

            session.request_continue()


def test_django_breakpoint_multiproc(start_django, django_server):
    bp_line = lines.app_py["bphome"]
    bp_var_content = "Django-Django-Test"

    with debug.Session() as parent_session:
        with start_django(parent_session, multiprocess=True):
            parent_session.set_breakpoints(paths.app_py, [bp_line])

        with parent_session.wait_for_next_subprocess() as child_session:
            with child_session.start():
                child_session.set_breakpoints(paths.app_py, [bp_line])

            with django_server as server:
                home_request = server.get("/home")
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
                    }
                )

                child_session.set_breakpoints(paths.app_py, [])
                child_session.request_continue()
                continued = child_session.wait_for_next_event("continued")
                assert continued == some.dict.containing(
                    {"allThreadsContinued": True}
                )
                assert bp_var_content in home_request.response_text(
                    timeout=DJANGO_RESPONSE_TIMEOUT
                )
