# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import fractions
from pathlib import Path
import sys
import textwrap

import pytest

from tests import debug
from tests.debug import runners, targets
from tests.patterns import some


@pytest.mark.parametrize("jmc", ["jmc", ""])
@pytest.mark.parametrize("target", targets.all_named)
def test_justmycode_frames(pyfile, target, run, jmc):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        import this  # @bp

        assert this

    with debug.Session() as session:
        session.config["justMyCode"] = bool(jmc)

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, all)

        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )
        if jmc:
            assert len(stop.frames) == 1
        else:
            assert len(stop.frames) >= 1

        session.request("stepIn", {"threadId": stop.thread_id})

        # With JMC, it should step out of the function, remaining in the same file.
        # Without JMC, it should step into stdlib.
        expected_path = some.path(code_to_debug)
        if not jmc:
            expected_path = ~expected_path
        session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(some.dap.source(expected_path), some.int)],
        )

        session.request_continue()


@pytest.mark.parametrize("target", targets.all_named)
def test_justmycode_step_into_callback(pyfile, target, run):
    """stepIn with justMyCode must skip library frames but still land on user
    code reached *through* a library call (e.g. a callback).

    Regression coverage for https://github.com/microsoft/debugpy/pull/1786:
    justMyCode was being ignored during stepping. The step must not stop inside
    the stdlib json encoder, but it must stop in the user's callback that the
    encoder invokes.
    """

    @pyfile
    def code_to_debug():
        import debuggee
        import json

        debuggee.setup()

        def to_serializable(obj):
            return list(obj)  # @callback

        result = json.dumps({1, 2, 3}, default=to_serializable)  # @dumps
        print(result)

    with debug.Session() as session:
        session.config["justMyCode"] = True

        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["dumps"])

        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "dumps")]
        )

        session.request("stepIn", {"threadId": stop.thread_id})

        # Must skip the json stdlib internals and land in the user callback.
        session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(code_to_debug, "callback")],
        )

        session.request_continue()


@pytest.mark.parametrize("framework", ["django", "flask"])
@pytest.mark.parametrize("jmc", [True, False])
@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch, runners.attach_connect["cli"]]),
    indirect=["run", "tracing_backend"],
)
def test_justmycode_framework_callback(
    pyfile, run, tracing_backend, framework, jmc
):
    @pyfile
    def code_to_debug():
        from contextlib import nullcontext
        from functools import partial
        import sys
        import debuggee

        debuggee.setup()
        framework = sys.argv[1]
        calls = []

        def view(*args, **kwargs):
            calls.append("callback")  # @callback
            return Response("callback")

        if framework == "django":
            import django
            from django.conf import settings
            from django.core.handlers.base import BaseHandler
            from django.http import HttpResponse as Response
            from django.test import RequestFactory
            from django.urls import path

            settings.configure(
                SECRET_KEY="test",
                ROOT_URLCONF=__name__,
                ALLOWED_HOSTS=["testserver"],
                MIDDLEWARE=[],
            )
            django.setup()
            urlpatterns = [path("", view)]  # noqa: F841
            request = RequestFactory().get("/")
            handler = BaseHandler()
            handler.load_middleware()
            dispatch = partial(handler.get_response, request)
            context = nullcontext()
        else:
            from flask import Flask, Response

            app = Flask(__name__)
            app.add_url_rule("/", view_func=view)
            dispatch = app.full_dispatch_request
            context = app.test_request_context("/")

        with context:
            response = dispatch()  # @dispatch
        assert response.status_code == 200
        assert calls == ["callback"]

    with debug.Session() as session:
        session.config.update({
            "justMyCode": jmc,
            "django": framework == "django",
            "jinja": framework == "flask",
        })
        with run(session, targets.Program(code_to_debug, args=[framework])):
            session.set_breakpoints(code_to_debug, ["dispatch"])
        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(code_to_debug, line="dispatch")]
        )
        session.request("stepIn", {"threadId": stop.thread_id})
        stop = session.wait_for_stop("step")
        if jmc:
            assert stop.frames[0] == some.dap.frame(code_to_debug, line="callback")
        else:
            source = stop.frames[0]["source"]["path"]
            assert source != some.path(code_to_debug)
            assert {"django", "flask", "werkzeug"}.intersection(Path(source).parts)
        session.request_continue()


@pytest.mark.parametrize(
    "scenario",
    [
        "path_include",
        "module_include",
        "jmc_only_control",
        "jmc_disabled_control",
    ],
)
@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch]),
    indirect=["run", "tracing_backend"],
)
def test_justmycode_step_into_selected_library(pyfile, run, tracing_backend, scenario):
    @pyfile
    def code_to_debug():
        import debuggee
        from fractions import Fraction
        from textwrap import dedent

        debuggee.setup()
        selected = dedent("  selected")  # @selected
        other = Fraction(1, 2)  # @other
        assert selected == "selected" and other.numerator == 1  # @after

    with debug.Session() as session:
        if scenario == "path_include":
            session.config.update(
                {
                    "justMyCode": True,
                    "rules": [{"path": textwrap.__file__, "include": True}],
                }
            )
        elif scenario == "module_include":
            session.config.update(
                {
                    "justMyCode": True,
                    "rules": [{"module": "textwrap", "include": True}],
                }
            )
        elif scenario == "jmc_only_control":
            session.config.update({"justMyCode": True, "rules": []})
        elif scenario == "jmc_disabled_control":
            session.config.update({"justMyCode": False, "rules": []})
        else:
            pytest.fail(scenario)

        with run(session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["selected"])

        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="selected")],
        )

        session.request("stepIn", {"threadId": stop.thread_id})

        if scenario in ("path_include", "module_include"):
            stop = session.wait_for_stop(
                "step",
                expected_frames=[
                    some.dap.frame(
                        some.dap.source(some.path(textwrap.__file__)),
                        line=some.int,
                        name="dedent",
                    ),
                    some.dap.frame(code_to_debug, line="selected"),
                ],
            )
            assert stop.frames[0].get("presentationHint") == "subtle"

            session.request("stepOut", {"threadId": stop.thread_id})
            stop = session.wait_for_stop(
                "step",
                expected_frames=[some.dap.frame(code_to_debug, line="other")],
            )

            session.request("stepIn", {"threadId": stop.thread_id})
            session.wait_for_stop(
                "step",
                expected_frames=[some.dap.frame(code_to_debug, line="after")],
            )
        elif scenario == "jmc_only_control":
            stop = session.wait_for_stop(
                "step",
                expected_frames=[some.dap.frame(code_to_debug, line="other")],
            )
            session.request("stepIn", {"threadId": stop.thread_id})
            session.wait_for_stop(
                "step",
                expected_frames=[some.dap.frame(code_to_debug, line="after")],
            )
        else:
            stop = session.wait_for_stop(
                "step",
                expected_frames=[
                    some.dap.frame(
                        some.dap.source(some.path(textwrap.__file__)),
                        line=some.int,
                        name="dedent",
                    ),
                    some.dap.frame(code_to_debug, line="selected"),
                ],
            )
            session.request("stepOut", {"threadId": stop.thread_id})
            stop = session.wait_for_stop(
                "step",
                expected_frames=[some.dap.frame(code_to_debug, line="other")],
            )
            session.request("stepIn", {"threadId": stop.thread_id})
            session.wait_for_stop(
                "step",
                expected_frames=[
                    some.dap.frame(
                        some.dap.source(some.path(fractions.__file__)),
                        line=some.int,
                    ),
                    some.dap.frame(code_to_debug, line="other"),
                ],
            )

        session.request_continue()


@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch]),
    indirect=["run", "tracing_backend"],
)
def test_justmycode_rules_specificity_and_user_exclude(
    pyfile, tmp_path, run, tracing_backend
):
    site_packages = tmp_path / "site-packages"
    mylib = site_packages / "mylib"
    mylib.mkdir(parents=True)
    (mylib / "__init__.py").write_text("")
    included_py = mylib / "included.py"
    included_py.write_text("def run():\n    return 'included'\n")
    excluded_py = mylib / "excluded.py"
    excluded_py.write_text("def run():\n    return 'excluded'\n")

    user_dir = tmp_path / "helpers"
    user_dir.mkdir()
    helper_py = user_dir / "user_helper.py"
    helper_py.write_text("def invoke(cb):\n    return cb()\n")

    @pyfile
    def code_to_debug():
        import debuggee
        import sys

        sys.path.insert(0, sys.argv[1])
        sys.path.insert(0, sys.argv[2])
        import mylib.excluded
        import mylib.included
        import user_helper

        debuggee.setup()

        def callback():
            return "callback"  # @callback

        first = mylib.included.run()  # @included
        second = mylib.excluded.run()  # @excluded
        third = user_helper.invoke(callback)  # @helper
        assert (first, second, third) == ("included", "excluded", "callback")  # @done

    with debug.Session() as session:
        session.config.update(
            {
                "justMyCode": True,
                "rules": [
                    {"path": str(mylib), "include": True},
                    {"path": str(excluded_py), "include": False},
                    {"module": "user_helper", "include": False},
                ],
            }
        )
        with run(
            session,
            targets.Program(code_to_debug, args=[str(site_packages), str(user_dir)]),
        ):
            session.set_breakpoints(code_to_debug, ["included"])

        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="included")],
        )

        # Included third-party library file is stepped into and visible in stack.
        session.request("stepIn", {"threadId": stop.thread_id})
        stop = session.wait_for_stop(
            "step",
            expected_frames=[
                some.dap.frame(
                    some.dap.source(some.path(str(included_py))), line=2, name="run"
                ),
                some.dap.frame(code_to_debug, line="included"),
            ],
        )

        # Return to caller, then verify narrower path exclude overrides directory include.
        session.request("stepOut", {"threadId": stop.thread_id})
        stop = session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(code_to_debug, line="excluded")],
        )
        session.request("stepIn", {"threadId": stop.thread_id})
        stop = session.wait_for_stop(
            "step",
            expected_frames=[some.dap.frame(code_to_debug, line="helper")],
        )

        # Excluded user module is skipped during stepIn and omitted from stack.
        session.request("stepIn", {"threadId": stop.thread_id})
        stop = session.wait_for_stop(
            "step",
            expected_frames=[
                some.dap.frame(code_to_debug, line="callback", name="callback"),
                some.dap.frame(code_to_debug, line="helper"),
            ],
        )
        assert stop.frames != some.list.containing(
            [some.dap.frame(some.dap.source(some.path(str(helper_py))), line=some.int)]
        )

        session.request_continue()


@pytest.mark.skipif(sys.version_info < (3, 14), reason="Requires PEP 649 __annotate__")
@pytest.mark.parametrize("jmc", [True, False])
@pytest.mark.parametrize(
    "run,tracing_backend",
    runners.with_tracing_backends([runners.launch]),
    indirect=["run", "tracing_backend"],
)
def test_justmycode_pep649_annotate(pyfile, run, tracing_backend, jmc):
    @pyfile
    def code_to_debug():
        import annotationlib
        import debuggee

        debuggee.setup()

        def custom_type():
            return int  # @helper

        def plain(x: int) -> str:
            return str(x)

        def with_helper(x: custom_type()) -> int:
            return x

        plain_ann = plain.__annotate__(annotationlib.Format.VALUE)  # @direct_call
        helper_ann = annotationlib.get_annotations(with_helper)  # @helper_call
        assert plain_ann == {"x": int, "return": str}  # @done
        assert helper_ann == {"x": int, "return": int}

    with debug.Session() as session:
        session.config["justMyCode"] = jmc
        with run(session, targets.Program(code_to_debug)):
            session.set_breakpoints(code_to_debug, ["direct_call"])

        stop = session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(code_to_debug, line="direct_call")],
        )
        session.request("stepIn", {"threadId": stop.thread_id})

        if jmc:
            stop = session.wait_for_stop(
                "step",
                expected_frames=[some.dap.frame(code_to_debug, line="helper_call")],
            )
            session.request("stepIn", {"threadId": stop.thread_id})
            stop = session.wait_for_stop(
                "step",
                expected_frames=[
                    some.dap.frame(code_to_debug, line="helper", name="custom_type"),
                    some.dap.frame(code_to_debug, line="helper_call", name="<module>"),
                ],
            )
            assert all(f.get("presentationHint") is None for f in stop.frames)
        else:
            stop = session.wait_for_stop(
                "step",
                expected_frames=[
                    some.dap.frame(code_to_debug, line=some.int, name="__annotate__"),
                    some.dap.frame(code_to_debug, line="direct_call", name="<module>"),
                ],
            )
            assert stop.frames[0].get("presentationHint") == "subtle"
            assert stop.frames[1].get("presentationHint") is None

        session.request_continue()
