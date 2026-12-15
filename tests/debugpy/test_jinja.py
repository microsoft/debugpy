# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest

from tests import debug, timeline
from tests.debug import runners, targets
from tests.patterns import some


pytestmark = pytest.mark.timeout(120)


def expect_validation(session, bp, valid):
    expected = dict(bp, verified=valid)
    expected.pop("message", None)
    if not valid:
        expected["message"] = "No executable code at this template line."
    session.wait_for_next_event(
        "breakpoint", {"reason": "changed", "breakpoint": expected}
    )


def test_anonymous_template_sources(pyfile, tracing_backend):
    outer = "outer \u00e9\r\n\r\n{{ render_inner() }}\r\n"
    inner = "inner \u00f8\r\n\r\n{{ missing.value }}\r\n"

    @pyfile
    def driver():
        import sys
        from jinja2 import Environment
        from jinja2.exceptions import UndefinedError
        import debuggee
        import debugpy

        debuggee.setup()
        environment = Environment()
        outer, inner = (environment.from_string(text) for text in sys.argv[1:])
        try:
            outer.render(render_inner=inner.render)
        except UndefinedError:
            debugpy.trigger_exception_handler()
        else:
            raise AssertionError("Expected the nested template to fail")

    with debug.Session() as session:
        session.config["jinja"] = True
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        with runners.launch(session, targets.Program(driver, args=[outer, inner])):
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})
        stop = session.wait_for_stop("exception")
        frames = [
            frame for frame in stop.frames
            if frame.get("source", {}).get("name") == "<template>"
        ]
        assert len(frames) >= 2
        references = set()
        texts = set()
        for frame in frames:
            source = frame["source"]
            assert "path" not in source
            assert frame["line"] == 3
            reference = source["sourceReference"]
            assert reference > 0
            references.add(reference)
            response = session.request("source", {"sourceReference": reference})
            assert response["mimeType"] == "text/plain"
            texts.add(response["content"])
        assert len(references) == 2
        assert texts == {outer, inner}
        (bp,) = session.request(
            "setBreakpoints",
            {"source": frames[0]["source"], "breakpoints": [{"line": 3}]},
        )["breakpoints"]
        assert not bp["verified"]
        session.request_continue()


def test_anonymous_template_syntax_source(pyfile, tracing_backend):
    content = "\u00e9\r\n\r\n{% invalid_tag %}\r\n"

    @pyfile
    def driver():
        import sys
        from jinja2 import Environment, TemplateSyntaxError
        import debuggee
        import debugpy

        debuggee.setup()
        try:
            Environment().from_string(sys.argv[1])
        except TemplateSyntaxError:
            debugpy.trigger_exception_handler()
        else:
            raise AssertionError("Expected template compilation to fail")

    with debug.Session() as session:
        session.config["jinja"] = True
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        with runners.attach_connect["cli"](session, targets.Program(driver, args=[content])):
            session.request("setExceptionBreakpoints", {"filters": ["uncaught"]})
        stop = session.wait_for_stop("exception")
        frame = stop.frames[0]
        assert frame["line"] == 3
        source = frame["source"]
        assert source["name"] == "<template>" and "path" not in source
        assert session.request("source", {"sourceReference": source["sourceReference"]}) == {
            "content": content, "mimeType": "text/plain"
        }
        session.request_continue()


def test_removed_template_source(pyfile, tmpdir, tracing_backend):
    path = tmpdir / "report.html"
    content = "<p>\u00e9</p>\n\n{{ value }}\n"
    path.write(content.encode("utf-8"), mode="wb")

    @pyfile
    def driver():
        import sys
        from pathlib import Path
        from jinja2 import Environment, FileSystemLoader
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        path = Path(sys.argv[1])
        environment = Environment(loader=FileSystemLoader(path.parent), cache_size=0)
        template = environment.get_template(path.name)
        path.unlink()
        assert template.render(value="first").endswith("first")
        path.write_text("updated\n\n{{ value }}\n", encoding="utf-8")
        template = environment.get_template(path.name)
        path.unlink()
        backchannel.send("replaced")
        assert backchannel.receive() == "render"
        assert template.render(value="second").endswith("second")

    with debug.Session() as session:
        session.config["jinja"] = True
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(driver, args=[path])):
            (bp,) = session.set_breakpoints(path, [3])
        expect_validation(session, bp, True)
        stop = session.wait_for_stop("breakpoint")
        source = stop.frames[0]["source"]
        reference = source["sourceReference"]
        assert reference > 0
        assert session.request("source", {"sourceReference": reference}) == {
            "content": content, "mimeType": "text/html"
        }
        session.request_continue()
        assert backchannel.receive() == "replaced"
        assert session.request("source", {"sourceReference": reference}) == {
            "content": "updated\n\n{{ value }}\n", "mimeType": "text/html"
        }
        backchannel.send("render")
        stop = session.wait_for_stop("breakpoint")
        assert stop.frames[0]["source"] == source
        session.request_continue()


def test_python_exec_with_environment_global(pyfile):
    @pyfile
    def code_to_exec():
        for value in range(3):
            answer = value  # @bp
        assert answer == 2

    @pyfile
    def code_to_debug():
        import sys
        from pathlib import Path
        from jinja2 import Environment
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        path = sys.argv[1]
        code = compile(Path(path).read_text(), path, "exec")
        backchannel.send("ready")
        for phase in ("unnamed", "named"):
            namespace = {"environment": Environment(), "__file__": path}
            if phase == "named":
                namespace["__name__"] = "application"
            assert backchannel.receive() == "execute-" + phase
            exec(code, namespace)
            assert namespace["answer"] == 2
            backchannel.send("executed-" + phase)

    line = code_to_exec.lines["bp"]
    with debug.Session() as session:
        session.config["jinja"] = True
        backchannel = session.open_backchannel()
        with runners.launch(
            session,
            targets.Program(code_to_debug, args=[str(code_to_exec)]),
        ):
            pass
        assert backchannel.receive() == "ready"
        for phase in ("unnamed", "named"):
            result = session.request(
                "setBreakpoints",
                {
                    "source": {"path": code_to_exec},
                    "breakpoints": [
                        {"line": line, "logMessage": f"python {phase} value={{value}}"},
                        {"line": line},
                    ],
                },
            )
            assert all(bp["verified"] for bp in result["breakpoints"])
            backchannel.send("execute-" + phase)
            for value in range(3):
                session.wait_for_next_event(
                    "output",
                    {
                        "category": "stdout",
                        "output": f"python {phase} value={value}\n",
                        "source": some.dap.source(code_to_exec),
                        "line": line,
                    },
                )
                stop = session.wait_for_stop(
                    "breakpoint",
                    expected_frames=[
                        some.dap.frame(code_to_exec, line="bp", name="<module>")
                    ],
                )
                assert stop.body["hitBreakpointIds"] == [result["breakpoints"][1]["id"]]
                assert session.get_variable("value")["value"] == str(value)
                session.request_continue()
            assert backchannel.receive() == "executed-" + phase
    assert session.output("stdout") == (
        "python unnamed value=0\npython unnamed value=1\npython unnamed value=2\n"
        "python named value=0\npython named value=1\npython named value=2\n"
    )


def test_cached_constructor_does_not_hit_generated_setup(pyfile, tmpdir):
    path = tmpdir / "template.html"
    path.write("{{ value }}")

    @pyfile
    def code_to_debug():
        import sys
        from pathlib import Path
        from jinja2 import Environment, Template
        import debuggee
        from debuggee import backchannel

        from_code = Template.from_code
        debuggee.setup()
        path = sys.argv[1]
        engine = Environment()
        code = engine.compile(Path(path).read_text(), filename=path)
        template = from_code(engine, code, {})
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        template = from_code(engine, code, {})
        assert template.render(value="hello") == "hello"
        backchannel.send("rendered")

    with debug.Session() as session:
        session.config["jinja"] = True
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(code_to_debug, args=[str(path)])):
            pass
        assert backchannel.receive() == "ready"
        result = session.request(
            "setBreakpoints",
            {
                "source": {"path": path},
                "breakpoints": [
                    {"line": 1, "logMessage": "template value={l_0_value}"},
                    {"line": 1},
                ],
            },
        )
        assert all(bp["verified"] for bp in result["breakpoints"])
        backchannel.send("render")
        session.wait_for_next_event(
            "output",
            {
                "category": "stdout",
                "output": "template value=hello\n",
                "source": some.dap.source(path),
                "line": 1,
            },
        )
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(path, line=1, name="template")],
        )
        assert stop.body["hitBreakpointIds"] == [result["breakpoints"][1]["id"]]
        session.request_continue()
        assert backchannel.receive() == "rendered"
    assert session.output("stdout") == "template value=hello\n"


@pytest.mark.parametrize("hashable", [False, True])
@pytest.mark.parametrize("enable_async", [False, True])
def test_equal_custom_templates_keep_distinct_breakpoint_bindings(
    pyfile, tmpdir, hashable, enable_async
):
    path = tmpdir / "template.html"
    path.write("\n{{ value }}")

    @pyfile
    def code_to_debug():
        import asyncio
        import sys
        from pathlib import Path
        from jinja2 import Environment, Template
        import debuggee
        from debuggee import backchannel

        class CustomTemplate(Template):
            def __eq__(self, other):
                return isinstance(other, CustomTemplate)

        if sys.argv[2] == "True":
            CustomTemplate.__hash__ = lambda self: 0
        engine = Environment(enable_async=sys.argv[3] == "True")
        engine.template_class = CustomTemplate
        debuggee.setup()
        path = sys.argv[1]
        old = CustomTemplate.from_code(
            engine, engine.compile("{{ value }}", filename=path), {}
        )
        template = CustomTemplate.from_code(
            engine, engine.compile(Path(path).read_text(), filename=path), {}
        )
        assert old is not template
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        if engine.is_async:
            output = asyncio.run(template.render_async(value="hello"))
        else:
            output = template.render(value="hello")
        assert output == "\nhello"
        backchannel.send("rendered")

    with debug.Session() as session:
        session.config["jinja"] = True
        backchannel = session.open_backchannel()
        with runners.launch(
            session,
            targets.Program(
                code_to_debug, args=[str(path), str(hashable), str(enable_async)]
            ),
        ):
            pass
        assert backchannel.receive() == "ready"
        result = session.request(
            "setBreakpoints",
            {
                "source": {"path": path},
                "breakpoints": [
                    {"line": 2, "logMessage": "custom value={l_0_value}"},
                    {"line": 2},
                    {"line": 1},
                ],
            },
        )
        assert [bp["verified"] for bp in result["breakpoints"]] == [True, True, False]
        backchannel.send("render")
        session.wait_for_next_event(
            "output",
            {
                "category": "stdout", "output": "custom value=hello\n",
                "source": some.dap.source(path), "line": 2,
            },
        )
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(path, line=2, name="template")],
        )
        assert stop.body["hitBreakpointIds"] == [result["breakpoints"][1]["id"]]
        session.request_continue()
        assert backchannel.receive() == "rendered"
    assert session.output("stdout") == "custom value=hello\n"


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
def test_template_executable_lines(pyfile, tmpdir, run, load_time):
    path = tmpdir / "template.html"
    path.write(
        "<h1>static</h1>\n"
        "\n"
        "{# comment #}\n"
        "{% if enabled %}\n"
        "{{ value }}\n"
        "{% endif %}\n"
        "{% macro greet(name) %}\n"
        "{{ name }}\n"
        "{% endmacro %}\n"
        "{{ greet(value) }}\n"
        "{% block body %}\n"
        "{{ value }}\n"
        "{% endblock %}\n"
        "static again\n"
    )

    @pyfile
    def code_to_debug():
        import sys
        from pathlib import Path
        from jinja2 import Environment
        import debuggee
        from debuggee import backchannel

        path, load_time = sys.argv[1:]
        engine = Environment()

        def load():
            code = engine.compile(Path(path).read_text(), filename=path)
            return engine.template_class.from_code(engine, code, {})

        if load_time == "before-activation":
            template = load()
        debuggee.setup()
        if load_time == "before-request":
            template = load()
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        if load_time == "after-request":
            template = load()
        assert "Hello Jinja" in template.render(enabled=True, value="Hello Jinja")
        backchannel.send("rendered")
        assert backchannel.receive() == "done"

    lines = list(range(1, 15)) + [99]
    executable = {4, 5, 7, 8, 10, 11, 12}
    with debug.Session() as session:
        session.config["jinja"] = True
        backchannel = session.open_backchannel()
        with run(session, targets.Program(code_to_debug, args=[str(path), load_time])):
            pass
        assert backchannel.receive() == "ready"
        bps = session.set_breakpoints(path, lines)
        pending = load_time != "before-request"
        for bp in bps:
            valid = bp["line"] in executable
            assert bp["verified"] is (valid and not pending)
            assert bp.get("message") == (
                "Waiting for template to be loaded to verify breakpoint."
                if pending else
                None if valid else "No executable code at this template line."
            )
        backchannel.send("render")
        if pending:
            for bp in bps:
                expect_validation(session, bp, bp["line"] in executable)
        for line in (4, 5, 7, 10, 8, 11, 12):
            stop = session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(path, line=line, name="template")],
            )
            assert stop.body["hitBreakpointIds"] == [bps[line - 1]["id"]]
            if line in (5, 8):
                variable = "value" if line == 5 else "name"
                assert session.get_variable(variable)["value"] == repr("Hello Jinja")
            session.request_continue()
        assert backchannel.receive() == "rendered"
        cached = session.set_breakpoints(path, lines)
        assert [bp["line"] for bp in cached] == lines
        assert [bp["verified"] for bp in cached] == [
            line in executable for line in lines
        ]
        backchannel.send("done")


@pytest.mark.parametrize("enable_async", [False, True])
def test_loop_hit_conditions_and_logpoint_locations(pyfile, tmpdir, enable_async):
    path = tmpdir / "loop.html"
    path.write(
        "static\n{% for item in items %}\n{{ item }}\n"
        "{{ item }}\n{% endfor %}\nstatic\n"
    )

    @pyfile
    def code_to_debug():
        import sys
        import asyncio
        from pathlib import Path
        from jinja2 import Environment, FileSystemLoader
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        path = Path(sys.argv[1])
        engine = Environment(
            loader=FileSystemLoader(str(path.parent)), enable_async=sys.argv[2] == "True"
        )
        template = engine.get_template(path.name)
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        if engine.is_async:
            asyncio.run(template.render_async(items=[1, 2, 3]))
        else:
            template.render(items=[1, 2, 3])
        backchannel.send("rendered")
        # Keep shutdown from racing delivery of the final logpoint events.
        assert backchannel.receive() == "done"

    with debug.Session() as session:
        session.config["jinja"] = True
        backchannel = session.open_backchannel()
        with runners.launch(
            session, targets.Program(code_to_debug, args=[str(path), str(enable_async)])
        ):
            pass
        assert backchannel.receive() == "ready"
        result = session.request(
            "setBreakpoints",
            {
                "source": {"path": path},
                "breakpoints": [
                    {"line": 3, "hitCondition": "2", "condition": "l_1_item == 2"},
                    {"line": 4, "logMessage": "item={l_1_item}"},
                ],
            },
        )
        assert all(bp["verified"] for bp in result["breakpoints"])
        backchannel.send("render")
        session.wait_for_next_event(
            "output",
            {
                "category": "stdout",
                "output": "item=1\n",
                "source": some.dap.source(path),
                "line": 4,
            },
        )
        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(path, line=3, name="template")],
        )
        assert stop.body["hitBreakpointIds"] == [result["breakpoints"][0]["id"]]
        assert session.get_variable("item")["value"] == "2"
        session.request_continue()
        for item in (2, 3):
            session.wait_for_next_event(
                "output",
                {
                    "category": "stdout",
                    "output": f"item={item}\n",
                    "source": some.dap.source(path),
                    "line": 4,
                },
            )
        assert backchannel.receive() == "rendered"
        backchannel.send("done")
    assert session.output("stdout") == "item=1\nitem=2\nitem=3\n"


@pytest.mark.parametrize("enable_async", [False, True])
def test_block_delegation_hits_once_per_invocation(pyfile, tmpdir, enable_async):
    path = tmpdir / "block.html"
    path.write("{% block body %}\n{{ value }}\n{% endblock %}")

    @pyfile
    def code_to_debug():
        import asyncio
        import sys
        from pathlib import Path
        from jinja2 import Environment
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        path = sys.argv[1]
        engine = Environment(enable_async=sys.argv[2] == "True")
        code = engine.compile(Path(path).read_text(), filename=path)
        template = engine.template_class.from_code(engine, code, {})
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        for value in ("one", "two"):
            if engine.is_async:
                asyncio.run(template.render_async(value=value))
            else:
                template.render(value=value)
        backchannel.send("rendered")

    with debug.Session() as session:
        session.config["jinja"] = True
        backchannel = session.open_backchannel()
        with runners.launch(
            session, targets.Program(code_to_debug, args=[str(path), str(enable_async)])
        ):
            pass
        assert backchannel.receive() == "ready"
        result = session.request(
            "setBreakpoints",
            {
                "source": {"path": path},
                "breakpoints": [
                    {"line": 1, "logMessage": "block entered"},
                    {"line": 1, "hitCondition": "2"},
                ],
            },
        )
        assert all(bp["verified"] for bp in result["breakpoints"])
        backchannel.send("render")
        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(path, line=1, name="template")],
        )
        assert session.get_variable("value")["value"] == repr("two")
        session.request_continue()
        assert backchannel.receive() == "rendered"
    assert session.output("stdout") == "block entered\nblock entered\n"


@pytest.mark.parametrize("inline_block", [False, True])
@pytest.mark.parametrize("enable_async", [False, True])
def test_call_block_hit_counts_and_logpoints(
    pyfile, tmpdir, inline_block, enable_async
):
    path = tmpdir / "call.html"
    path.write(
        "{% macro wrap() %}\n{{ caller() }}\n{% endmacro %}\n"
        "{% for item in items %}\n{% call wrap() %}"
        + ("" if inline_block else "\n")
        + "{{ item }}{% endcall %}\n{% endfor %}"
    )

    @pyfile
    def code_to_debug():
        import asyncio
        import sys
        from pathlib import Path
        from jinja2 import Environment
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        path = sys.argv[1]
        engine = Environment(enable_async=sys.argv[2] == "True")
        code = engine.compile(Path(path).read_text(), filename=path)
        template = engine.template_class.from_code(engine, code, {})
        backchannel.send("ready")
        for phase in ("all", "second"):
            assert backchannel.receive() == "render-" + phase
            if engine.is_async:
                asyncio.run(template.render_async(items=[1, 2, 3]))
            else:
                template.render(items=[1, 2, 3])
            backchannel.send("rendered-" + phase)

    with debug.Session() as session:
        session.config["jinja"] = True
        backchannel = session.open_backchannel()
        with runners.launch(
            session, targets.Program(code_to_debug, args=[str(path), str(enable_async)])
        ):
            pass
        assert backchannel.receive() == "ready"
        for phase, hit_condition in (("all", None), ("second", "2")):
            breakpoint = {"line": 5}
            if hit_condition is not None:
                breakpoint["hitCondition"] = hit_condition
            # Replacing the breakpoints also starts a fresh hit counter.
            result = session.request(
                "setBreakpoints",
                {
                    "source": {"path": path},
                    "breakpoints": [
                        {"line": 5, "logMessage": f"call {phase} item={{l_1_item}}"},
                        breakpoint,
                    ],
                },
            )
            assert all(bp["verified"] for bp in result["breakpoints"])
            backchannel.send("render-" + phase)
            for item in (1, 2, 3):
                session.wait_for_next_event(
                    "output",
                    {
                        "category": "stdout",
                        "output": f"call {phase} item={item}\n",
                        "source": some.dap.source(path),
                        "line": 5,
                    },
                )
                if hit_condition is None or item == 2:
                    stop = session.wait_for_stop(
                        "breakpoint",
                        expected_frames=[some.dap.frame(path, line=5, name="template")],
                    )
                    assert stop.body["hitBreakpointIds"] == [result["breakpoints"][1]["id"]]
                    assert session.get_variable("item")["value"] == str(item)
                    session.request_continue()
            assert backchannel.receive() == "rendered-" + phase
    assert session.output("stdout") == (
        "call all item=1\ncall all item=2\ncall all item=3\n"
        "call second item=1\ncall second item=2\ncall second item=3\n"
    )


@pytest.mark.parametrize("enable_async", [False, True])
def test_same_line_call_blocks_keep_stops_and_logpoints(pyfile, tmpdir, enable_async):
    path = tmpdir / "calls.html"
    path.write(
        "{% call wrap() %}first{% endcall %}{% if flag %}{% call wrap() %}\n"
        "{{ value }}{% endcall %}{% endif %}"
    )

    @pyfile
    def code_to_debug():
        import sys
        import asyncio
        from pathlib import Path
        from jinja2 import Environment, FileSystemLoader
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        path = Path(sys.argv[1])
        engine = Environment(
            loader=FileSystemLoader(str(path.parent)), enable_async=sys.argv[2] == "True"
        )
        template = engine.get_template(path.name)
        backchannel.send("ready")
        for flag in (False, True, False):
            assert backchannel.receive() == "render"
            variables = dict(flag=flag, value="second", wrap=lambda caller: caller())
            if engine.is_async:
                output = asyncio.run(template.render_async(**variables))
            else:
                output = template.render(**variables)
            assert output == ("first\nsecond" if flag else "first")
            backchannel.send("rendered")

    with debug.Session() as session:
        session.config["jinja"] = True
        backchannel = session.open_backchannel()
        with runners.launch(
            session, targets.Program(code_to_debug, args=[str(path), str(enable_async)])
        ):
            pass
        assert backchannel.receive() == "ready"
        result = session.request(
            "setBreakpoints",
            {
                "source": {"path": path},
                "breakpoints": [
                    {"line": 1, "logMessage": "call flag={l_0_flag}"},
                    {"line": 1},
                ],
            },
        )
        assert all(bp["verified"] for bp in result["breakpoints"])
        for flag in (False, True, False):
            backchannel.send("render")
            for _ in range(2 if flag else 1):
                stop = session.wait_for_stop(
                    "breakpoint",
                    expected_frames=[some.dap.frame(path, line=1, name="template")],
                )
                assert stop.body["hitBreakpointIds"] == [result["breakpoints"][1]["id"]]
                session.request_continue()
            assert backchannel.receive() == "rendered"
    assert session.output("stdout") == (
        "call flag=False\ncall flag=True\ncall flag=True\ncall flag=False\n"
    )


@pytest.mark.parametrize("inline_block", [False, True])
@pytest.mark.parametrize("enable_async", [False, True])
def test_preloaded_inheritance_and_include(
    pyfile, tmpdir, tracing_backend, inline_block, enable_async
):
    child = tmpdir / "child.html"
    parent = tmpdir / "base.html"
    included = tmpdir / "included.html"
    child.write(
        '{% extends "base.html" %}\n{% block body %}'
        + ("" if inline_block else "\n") + '{{ value }}\n'
        '{% include "included.html" %}\n{% endblock %}\n'
    )
    parent.write("static\n{% block body %}\n{{ default }}\n{% endblock %}\n{{ tail }}")
    included.write(
        "{# comment #}\n{{ deliver(value) }}"
        if enable_async else "{# comment #}\n{{ value }}"
    )

    @pyfile
    def code_to_debug():
        import sys
        import asyncio
        from jinja2 import Environment, FileSystemLoader
        import debuggee
        from debuggee import backchannel

        enable_async = sys.argv[2] == "async"
        engine = Environment(
            loader=FileSystemLoader(sys.argv[1]), enable_async=enable_async
        )
        templates = [
            engine.get_template(name)
            for name in ("child.html", "base.html", "included.html")
        ]
        debuggee.setup()
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        if enable_async:
            async def render():
                entered = asyncio.Event()
                release = asyncio.Event()

                async def deliver(value):
                    entered.set()
                    await release.wait()
                    return value

                task = asyncio.create_task(templates[0].render_async(
                    value="hello", tail="bye", deliver=deliver
                ))
                await entered.wait()
                assert not task.done()
                backchannel.send("awaiting")
                assert backchannel.receive() == "resume"
                release.set()
                return await task

            result = asyncio.run(render())
        else:
            result = templates[0].render(value="hello", tail="bye")
        assert "hello" in result and "bye" in result
        backchannel.send("rendered")

    with debug.Session() as session:
        session.config["jinja"] = True
        backchannel = session.open_backchannel()
        with runners.attach_connect["api"](
            session, targets.Program(
                code_to_debug, args=[str(tmpdir), "async" if enable_async else "sync"]
            )
        ):
            pass
        assert backchannel.receive() == "ready"
        expected = [(child, 2 if inline_block else 3), (included, 2), (parent, 5)]
        bps = [session.set_breakpoints(path, [line])[0] for path, line in expected]
        assert all(not bp["verified"] for bp in bps)
        backchannel.send("render")
        expect_validation(session, bps[0], True)
        expect_validation(session, bps[2], True)
        for (path, line), bp in zip(expected, bps):
            if path == included:
                expect_validation(session, bp, True)
            stop = session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(path, line=line, name="template")],
            )
            assert stop.body["hitBreakpointIds"] == [bp["id"]]
            assert session.get_variable("value")["value"] == repr("hello")
            session.request_continue()
            if enable_async and path == included:
                assert backchannel.receive() == "awaiting"
                backchannel.send("resume")
        assert backchannel.receive() == "rendered"


@pytest.mark.parametrize("with_context", [False, True])
@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_imported_macro_scopes(
    pyfile, tmpdir, run, tracing_backend, with_context
):
    template = tmpdir / "template.html"
    macros = tmpdir / "macros.html"
    template.write(
        "{% set value = 'caller' %}\n"
        '{% import "macros.html" as macros '
        + ("with" if with_context else "without")
        + " context %}\n"
        "{{ macros.show('argument') }}\n"
        "{{ value }}\n"
    )
    macros.write(
        "{% macro show(value) %}\n"
        "{{ value }}|{{ outer|default('isolated') }}\n"
        "{% endmacro %}\n"
    )

    @pyfile
    def code_to_debug():
        import sys
        from jinja2 import Environment, FileSystemLoader
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        engine = Environment(loader=FileSystemLoader(sys.argv[1]))
        templates = [engine.get_template(name) for name in ("macros.html", "template.html")]
        backchannel.send("ready")
        assert backchannel.receive() == "render"
        result = templates[1].render(outer={"details": {"rank": 7}})
        assert "argument" in result and "caller" in result
        assert ("isolated" not in result) == (sys.argv[2] == "with")
        backchannel.send("rendered")

    with debug.Session() as session:
        session.config["jinja"] = True
        backchannel = session.open_backchannel()
        with run(
            session,
            targets.Program(
                code_to_debug, args=[str(tmpdir), "with" if with_context else "without"]
            ),
        ):
            pass
        assert backchannel.receive() == "ready"
        for path, line in ((macros, 2), (template, 4)):
            assert session.set_breakpoints(path, [line])[0]["verified"]
        backchannel.send("render")
        for path, line, value in ((macros, 2, "argument"), (template, 4, "caller")):
            stop = session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(path, line=line, name="template")],
            )
            variables = session.get_variables(frame_id=stop.frame_id)
            assert variables["value"]["value"] == repr(value)
            assert session.request(
                "evaluate", {"frameId": stop.frame_id, "expression": "value"}
            )["result"] == repr(value)
            if path == macros and not with_context:
                if "outer" in variables:
                    assert variables["outer"]["type"] != "dict"
                result = session.request(
                    "evaluate",
                    {
                        "frameId": stop.frame_id,
                        "expression": "isinstance(locals().get('outer'), dict)",
                    },
                )
                assert result["result"] == "False"
            else:
                children = session.request(
                    "variables",
                    {"variablesReference": variables["outer"]["variablesReference"]},
                )["variables"]
                details = next(v for v in children if v["name"] == "'details'")
                nested = session.request(
                    "variables", {"variablesReference": details["variablesReference"]},
                )["variables"]
                assert any(v["name"] == "'rank'" and v["value"] == "7" for v in nested)
                assert session.request(
                    "evaluate",
                    {"frameId": stop.frame_id, "expression": "outer['details']['rank']"},
                )["result"] == "7"
            session.request_continue()
        assert backchannel.receive() == "rendered"
