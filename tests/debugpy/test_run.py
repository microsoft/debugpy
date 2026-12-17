# coding: utf-8
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import json
import os
import pytest
import re
import subprocess
import sys
import threading
import time
import venv
import zipfile
from pathlib import Path

import coverage
import debugpy
from debugpy.common import log, messaging
from tests import debug, test_data, timeline
from tests.debug import runners, session as debug_session, targets
from tests.patterns import dap, some


@pytest.mark.parametrize("run", runners.all)
@pytest.mark.parametrize("target", targets.all)
def test_run(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import os
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        print("begin")
        backchannel.send(os.path.abspath(sys.modules["debugpy"].__file__))
        assert backchannel.receive() == "continue"
        print("end")

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            pass

        expected_debugpy_path = os.path.abspath(debugpy.__file__)
        assert backchannel.receive() == some.str.matching(
            re.escape(expected_debugpy_path) + r"(c|o)?"
        )

        backchannel.send("continue")
        session.wait_for_next_event("terminated")
        session.proceed()


@pytest.fixture(scope="module")
def console_script_environment(tmp_path_factory):
    root = tmp_path_factory.mktemp("console-script")
    venv.create(root)
    python = root / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    site_packages = Path(
        subprocess.check_output(
            [python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
            text=True,
        ).strip()
    )
    module = site_packages / "debugpy_test_tool_impl.py"
    module.write_text(
        "import sys\n"
        "import json\n"
        "def main():\n"
        "    assert __name__ == 'debugpy_test_tool_impl'\n"
        "    print(json.dumps(sys.argv))\n"
        "    return 7\n",
        encoding="utf-8",
    )
    (site_packages / "debugpy_test_unrelated.py").write_text(
        "raise RuntimeError('unrelated entry point imported')\n", encoding="utf-8"
    )
    (site_packages / "debugpy_test_tool_alias.py").write_text(
        "from debugpy_test_tool_impl import main\n", encoding="utf-8"
    )
    (site_packages / "debugpy_test_tool_preload.pth").write_text(
        "import os; os.environ.get('DEBUGPY_TEST_PRELOAD_CONSOLE_SCRIPT')"
        " and __import__('debugpy_test_tool_alias')\n",
        encoding="utf-8",
    )
    for package, scripts in (
        (
            "debugpy_test_tools",
            "debugpy-test-tool = debugpy_test_tool_impl:main\n"
            "debugpy-test-preloaded = debugpy_test_tool_alias:main\n"
            "debugpy-test-duplicate = debugpy_test_unrelated:main\n",
        ),
        (
            "debugpy_test_other",
            "debugpy-test-duplicate = debugpy_test_unrelated:main\n"
            "debugpy-test-other = debugpy_test_unrelated:main\n",
        ),
    ):
        dist = site_packages / f"{package}-1.0.dist-info"
        dist.mkdir()
        (dist / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {package}\nVersion: 1.0\n", encoding="utf-8"
        )
        (dist / "entry_points.txt").write_text(
            "[console_scripts]\n" + scripts, encoding="utf-8"
        )
    return str(python), str(module)


@pytest.mark.parametrize("no_debug", [False, True])
def test_console_script_launch(console_script_environment, no_debug):
    python, module = console_script_environment
    name = "debugpy-test-tool"
    args = ["--listen", "two words", "", "a'b"]
    with debug.Session() as session:
        session.expected_exit_code = some.int
        session.config.update(
            {
                "python": [python],
                "console": "integratedTerminal" if no_debug else "internalConsole",
                "consoleScript": name,
                "args": args,
                "noDebug": no_debug,
                "justMyCode": False,
                "redirectOutput": True,
                "subProcess": False,
            }
        )
        session.spawn_adapter()
        launch = session.request_launch()
        if not no_debug:
            assert launch is not None
            with launch:
                session.set_breakpoints(module, [2])
            stopped = session.wait_for_stop(
                expected_frames=[dap.frame(dap.source(module), 2)]
            )
            assert stopped.body["reason"] == "breakpoint"
            session.request_continue()
        session.wait_for_next_event("terminated")
        assert session.exit_code == 7
        assert [event["name"] for event in session.all_events("process")] == [name]
        assert session.output("stdout") == json.dumps([name, *args]) + "\n"
        assert "unrelated entry point imported" not in session.output("stderr")


@pytest.mark.parametrize("mode", ["entry", "breakpoint", "preloaded"])
def test_console_script_stop_on_entry(
    console_script_environment, tracing_backend, mode
):
    python, module = console_script_environment
    preloaded = mode == "preloaded"
    name = "debugpy-test-preloaded" if preloaded else "debugpy-test-tool"
    line = 4 if preloaded else 1
    with debug.Session() as session:
        session.expected_exit_code = 7
        session.config.update(
            {
                "python": [python],
                "console": "internalConsole",
                "consoleScript": name,
                "stopOnEntry": True,
                "redirectOutput": True,
                "subProcess": False,
            }
        )
        if preloaded:
            session.config.env["DEBUGPY_TEST_PRELOAD_CONSOLE_SCRIPT"] = "1"
        session.spawn_adapter()
        launch = session.request_launch()
        assert launch is not None
        with launch:
            if mode == "breakpoint":
                session.set_breakpoints(module, [line])

        first = session.wait_for_next(
            timeline.Event("stopped") | timeline.Event("terminated"), observe=False
        )
        assert first.event == "stopped", "Console script exited without stopping"
        session.wait_for_stop(
            "breakpoint" if mode == "breakpoint" else "entry",
            expected_frames=[dap.frame(dap.source(module), line)],
        )
        session.request_continue()
        last = session.wait_for_next(
            timeline.Event("stopped") | timeline.Event("terminated")
        )
        assert last.event == "terminated"
        assert session.output("stdout") == json.dumps([name]) + "\n"


@pytest.mark.parametrize(
    "name, error",
    [
        ("debugpy-test-missing", "is not installed"),
        ("debugpy-test-duplicate", "is ambiguous"),
    ],
)
def test_console_script_resolution_error(console_script_environment, name, error):
    python, _ = console_script_environment
    with debug.Session() as session:
        session.expected_exit_code = some.int
        session.config.update(
            {
                "python": [python],
                "console": "internalConsole",
                "consoleScript": name,
                "subProcess": False,
            }
        )
        session.spawn_adapter()
        launch = session.request_launch()
        assert launch is not None
        with launch:
            pass
        session.wait_for_next_event("terminated")
        assert session.exit_code == 1
        assert session.output("stdout") == ""
        assert (
            session.output("stderr")
            == f"Console script {name!r} {error} in the selected Python.\n"
        )


@pytest.mark.parametrize(
    "target, error",
    [
        ({}, "must be specified"),
        ({"consoleScript": ""}, "non-empty name"),
        *(
            ({"consoleScript": "test-tool", key: "test"}, "mutually exclusive")
            for key in ("program", "module", "code")
        ),
    ],
)
def test_console_script_launch_validation(target, error):
    with debug.Session() as session:
        session.expected_exit_code = None
        session.spawn_adapter()
        with pytest.raises(messaging.MessageHandlingError, match=error):
            session.request("launch", target, freeze=False)


@pytest.mark.parametrize(
    "run, no_debug",
    [
        pytest.param(runners.launch["internalConsole"], False, id="debug-launch"),
        pytest.param(runners.attach_connect["api"], False, id="attach-connect"),
        pytest.param(runners.attach_listen["cli"], False, id="attach-listen"),
        pytest.param(runners.launch["integratedTerminal"], True, id="noDebug-launch"),
    ],
)
def test_start_after_rejected_request(pyfile, run, no_debug):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        print("profile-ready")
        backchannel.send("ready")  # @bp
        assert backchannel.receive() == "exit"

    with debug.Session() as session:
        session.config["noDebug"] = no_debug
        session.config["redirectOutput"] = True
        backchannel = session.open_backchannel()
        rejected = False

        def before_request(command, arguments):
            nonlocal rejected
            if command != run.request or rejected:
                return
            rejected = True
            with pytest.raises(messaging.MessageHandlingError, match="noDebug"):
                session.request("attach", {"noDebug": True}, freeze=False)
            with pytest.raises(messaging.MessageHandlingError):
                session.request("launch", {"noDebug": True}, freeze=False)
            with pytest.raises(
                messaging.MessageHandlingError, match="Server is not available"
            ):
                session.request("threads", freeze=False)

        session.before_request = before_request
        if no_debug:
            run(session, targets.Program(code_to_debug))
        else:
            with run(session, targets.Program(code_to_debug)):
                session.set_breakpoints(code_to_debug, ["bp"])
            session.wait_for_stop(
                "breakpoint", expected_frames=[some.dap.frame(code_to_debug, "bp")]
            )
            session.request_continue()
        assert rejected
        assert backchannel.receive() == "ready"
        if no_debug:
            with pytest.raises(
                messaging.MessageHandlingError, match="Server is not available"
            ):
                session.set_breakpoints(code_to_debug, ["bp"])
        backchannel.send("exit")
        session.wait_for_next_event("terminated")
        assert "profile-ready" in session.output("stdout")


@pytest.mark.parametrize(
    "run",
    [
        runners.launch["internalConsole"],
        runners.attach_listen["cli"],
        runners.attach_connect["cli"],
    ],
)
def test_cli_code_runs_as_main(pyfile, run, tracing_backend):
    @pyfile
    def code_to_debug():
        import atexit
        import builtins
        import pickle
        import sys
        from importlib.machinery import BuiltinImporter

        import debuggee

        debuggee.setup()

        class Point:
            pass

        def report(phase):
            assert __name__ == Point.__module__ == "__main__"
            assert sys.modules["__main__"].__dict__ is globals()
            assert sys.modules["__mp_main__"] is sys.modules["__main__"]
            assert __builtins__ is builtins
            assert __loader__ is BuiltinImporter
            assert __package__ is __spec__ is None
            assert "__file__" not in globals()
            assert type(pickle.loads(pickle.dumps(Point()))) is Point
            print(phase, flush=True)

        assert sys.argv == ["-c", "arg"]  # @bp
        if not (sys.flags.isolated or getattr(sys.flags, "safe_path", False)):
            assert sys.path[0] == ""
        if __name__ == "__main__":
            report("main")
            atexit.register(report, "atexit")
        sys.exit(23)

    target = targets.Code(code_to_debug, args=["arg"])
    line = target.lines["bp"]
    with debug.Session() as session:
        session.config["redirectOutput"] = True
        session.config["subProcess"] = True
        session.expected_exit_code = 23
        with run(session, target):
            (bp,) = session.set_breakpoints(target.co_filename, [line])
            assert bp["verified"]

        session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(target.source, line)]
        )
        session.request_continue()
        session.wait_for_exit()
        assert session.exit_code == 23
        assert session.output("stdout").splitlines() == ["main", "atexit"]


def test_cli_file_main_module_alias(pyfile):
    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(sys.modules["__main__"] is sys.modules.get("__mp_main__"))

    with debug.Session() as session:
        backchannel = session.open_backchannel()

        with runners.launch["internalConsole"](session, targets.Program(code_to_debug)):
            pass

        assert backchannel.receive() is True


def test_cli_zipapp(tmpdir):
    zipapp = tmpdir.join("application.pyz")
    source = (
        "import sys\n"
        "import debuggee\n"
        "from debuggee import backchannel\n"
        "\n"
        "debuggee.setup()\n"
        "backchannel.send({\n"
        "    'target': 'zipapp',\n"
        "    'aliases_match': (\n"
        "        sys.modules['__main__'] is sys.modules.get('__mp_main__')\n"
        "    ),\n"
        "})\n"
    )

    with zipfile.ZipFile(str(zipapp), "w") as archive:
        archive.writestr("__main__.py", source)

    program = targets.Program(None)
    program.filename = zipapp

    with debug.Session() as session:
        backchannel = session.open_backchannel()

        with runners.launch["internalConsole"](session, program):
            pass

        assert backchannel.receive() == {
            "target": "zipapp",
            "aliases_match": True,
        }


def test_cli_directory_main_module_alias(tmpdir):
    directory = tmpdir.mkdir("application")
    directory.join("__main__.py").write(
        "import sys\n"
        "import debuggee\n"
        "from debuggee import backchannel\n"
        "\n"
        "debuggee.setup()\n"
        "backchannel.send(\n"
        "    sys.modules['__main__'] is sys.modules.get('__mp_main__')\n"
        ")\n"
    )

    program = targets.Program(None)
    program.filename = directory

    with debug.Session() as session:
        backchannel = session.open_backchannel()

        with runners.launch["internalConsole"](session, program):
            pass

        assert backchannel.receive() is True


@pytest.mark.parametrize("target_kind", ["file", "code", "directory", "archive"])
@pytest.mark.parametrize(
    "python_arg",
    [
        "-I",
        pytest.param(
            "-P",
            marks=pytest.mark.skipif(
                sys.version_info < (3, 11), reason="-P requires Python 3.11+"
            ),
        ),
    ],
)
def test_cli_restricted_import_path_startup(tmpdir, target_kind, python_arg):
    source = (
        "import sys\n"
        "assert sys.flags.isolated or getattr(sys.flags, 'safe_path', False)\n"
        "print('restricted target ran')\n"
    )
    if target_kind == "code":
        target = targets.Code(code=source)
    else:
        if target_kind == "file":
            filename = tmpdir.join("script.py")
            filename.write(source)
        elif target_kind == "directory":
            filename = tmpdir.mkdir("application")
            filename.join("__main__.py").write(source)
        else:
            filename = tmpdir.join("application.pyz")
            with zipfile.ZipFile(filename.strpath, "w") as archive:
                archive.writestr("__main__.py", source)
        target = targets.Program(None)
        target.filename = filename

    with debug.Session() as session:
        session.config["pythonArgs"] = [python_arg]
        session.config["redirectOutput"] = True
        with runners.launch["internalConsole"](session, target):
            pass

    assert session.output("stdout") == "restricted target ran\n"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="-P requires Python 3.11+")
def test_cli_safe_path_module_lookup(pyfile, tmpdir):
    @pyfile
    def code_to_debug():
        import sys

        assert sys.flags.safe_path
        print("explicit module ran")  # @bp

    import_dir = tmpdir.mkdir("explicit")
    package = import_dir.mkdir("_debugpy_safe_path_package")
    package.join("__init__.py").write("")
    module = package.join("child.py")
    code_to_debug.copy(module)

    cwd = tmpdir.mkdir("cwd")
    shadow_package = cwd.mkdir("_debugpy_safe_path_package")
    imported = tmpdir.join("cwd_package_imported")
    shadow_package.join("__init__.py").write(
        f"with open({imported.strpath!r}, 'w'):\n    pass\n"
    )
    shadow_package.join("child.py").write("pass\n")

    with debug.Session() as session:
        session.config["pythonArgs"] = ["-P"]
        session.config.env["PYTHONPATH"] = import_dir.strpath
        session.config["redirectOutput"] = True
        with runners.launch["internalConsole"](
            session,
            targets.Module(name="_debugpy_safe_path_package.child"),
            cwd=cwd,
        ):
            session.set_breakpoints(module, all)

        assert not imported.check()
        session.wait_for_stop(
            "breakpoint",
            expected_frames=[some.dap.frame(module, line="bp")],
        )
        session.request_continue()

    assert session.output("stdout") == "explicit module ran\n"
    assert not imported.check()


@pytest.mark.parametrize(
    "coverage_mode", ["none", "ctrace", "pytrace", "disabled", "sysmon"]
)
def test_pytest_cov_settrace_warning(tmp_path, tracing_backend, coverage_mode):
    if tracing_backend == "monitoring" and coverage_mode not in {"none", "ctrace"}:
        pytest.skip(
            "Additional false-positive cases only exercise the settrace warning"
        )
    if coverage_mode == "sysmon" and not hasattr(sys, "monitoring"):
        pytest.skip("Coverage's sysmon core requires sys.monitoring")

    # Use a tracer that actually takes sys.settrace even on Python versions
    # where coverage defaults to sys.monitoring.
    if coverage_mode == "ctrace":
        pytest.importorskip("coverage.tracer")
    pytest.importorskip("pytest_cov")
    source = tmp_path / "test_sample.py"
    source.write_text(
        "def test_assignment():\n    answer = 42\n    assert answer == 42\n",
        encoding="utf-8",
    )
    config = tmp_path / "pytest.ini"
    config.write_text(
        "[pytest]\naddopts = --cov=. --cov-report= --cov-config=coverage.ini\n"
        if coverage_mode == "disabled"
        else "[pytest]\n",
        encoding="utf-8",
    )
    cov_config = tmp_path / "coverage.ini"
    cov_config.write_text(
        "[run]\ndata_file = coverage.data\n"
        + ("timid = True\n" if coverage_mode == "pytrace" else ""),
        encoding="utf-8",
    )
    plugins = "" if coverage_mode == "pytrace" else "pytest_cov.plugin"
    conftest = tmp_path / "conftest.py"
    conftest.write_text(
        f"import os\n\nassert os.environ.get('PYTEST_PLUGINS') == {plugins!r}\n",
        encoding="utf-8",
    )
    args = ["-q", "-p", "no:cacheprovider", "-c", str(config), str(source)]
    if not plugins:
        args += ["-p", "pytest_cov.plugin"]
    if coverage_mode in {"ctrace", "pytrace", "sysmon"}:
        args += ["--cov=.", "--cov-report=", "--cov-config=coverage.ini"]
    elif coverage_mode == "disabled":
        args += ["--no-cov"]

    conflict = tracing_backend == "settrace" and coverage_mode in {"ctrace", "pytrace"}
    with debug.Session() as session:
        session.config.env.update(
            {
                "COVERAGE_CORE": "sysmon" if coverage_mode == "sysmon" else "ctrace",
                "PYTEST_ADDOPTS": "",
                "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                "PYTEST_PLUGINS": plugins,
                "PYTEST_XDIST_WORKER": "",
            }
        )
        session.config["pythonArgs"] = ["-Xfrozen_modules=off"]
        with runners.launch["internalConsole"](
            session, targets.Module(name="pytest", args=args), cwd=str(tmp_path)
        ):
            (bp,) = session.set_breakpoints(str(source), [2])
            assert bp["verified"] and bp["line"] == 2

        first = session.wait_for_next(
            timeline.Event("stopped") | timeline.Event("terminated")
        )
        if first.event == "stopped":
            assert first.body["reason"] == "breakpoint"
            frames = session.request(
                "stackTrace", {"threadId": first.body["threadId"]}
            )["stackFrames"]
            assert frames[0]["line"] == 2
            assert os.path.samefile(frames[0]["source"]["path"], source)
            session.request_continue()
        session.wait_for_exit()
        warnings = [
            event["output"]
            for event in session.all_events("output")
            if "pytest-cov replaced debugpy" in event["output"]
        ]
        if conflict:
            assert first.event == "terminated"
            assert len(warnings) == 1
            assert "--no-cov" in warnings[0] and "sys.monitoring" in warnings[0]
            assert warnings[0] == session.output("important")
        else:
            assert first.event == "stopped"
            assert not warnings
        assert session.exit_code == 0

    if coverage_mode in {"ctrace", "pytrace", "sysmon"}:
        data = coverage.CoverageData(basename=str(tmp_path / "coverage.data"))
        data.read()
        assert 2 in (data.lines(str(source)) or ())
    else:
        assert not (tmp_path / "coverage.data").exists()


@pytest.mark.parametrize("run", [runners.launch["internalConsole"]])
def test_run_relative_path(pyfile, run):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        import os

        backchannel.send(os.getcwd())  # @bp1
        assert backchannel.receive() == "continue"

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        code_to_debug = str(code_to_debug)
        cwd = os.path.dirname(os.path.dirname(code_to_debug))

        program = targets.Program(code_to_debug)
        program.make_relative(cwd)
        with run(session, program):
            session.set_breakpoints(code_to_debug, all)

        session.wait_for_stop()
        session.request_continue()

        debuggee_cwd = backchannel.receive()
        backchannel.send("continue")
        session.wait_for_next_event("terminated")
        session.proceed()

    # Verify the debuggee ran with the expected working directory
    assert debuggee_cwd == cwd


@pytest.mark.parametrize("run", [runners.launch["internalConsole"]])
def test_run_relative_path_file_is_absolute(pyfile, run):
    # Regression for https://github.com/microsoft/debugpy/issues/1499: when the
    # program is launched with a relative "program" + "cwd", the main script's
    # __file__ must still be an absolute path, matching CPython's command-line
    # behavior (bpo-20443, Python 3.9+). Old debugpy left __file__ relative
    # because runpy.run_path() uses the path exactly as given.
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(__file__)  # noqa: F821 - __file__ is defined at runtime
        assert backchannel.receive() == "continue"

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        code_to_debug = str(code_to_debug)
        cwd = os.path.dirname(os.path.dirname(code_to_debug))

        program = targets.Program(code_to_debug)
        program.make_relative(cwd)
        with run(session, program):
            pass

        reported_file = backchannel.receive()
        backchannel.send("continue")
        session.wait_for_next_event("terminated")
        session.proceed()

    assert os.path.isabs(reported_file), "__file__ should be absolute, got " + repr(
        reported_file
    )
    assert os.path.abspath(reported_file) == os.path.abspath(code_to_debug)


@pytest.mark.parametrize("run", runners.all_launch)
def test_run_submodule(run):
    with debug.Session() as session:
        session.config["cwd"] = test_data / "testpkgs"

        backchannel = session.open_backchannel()
        with run(session, targets.Module(name="pkg1.sub")):
            pass

        assert backchannel.receive() == "ok"


@pytest.mark.parametrize("run", runners.all_launch_terminal)
@pytest.mark.parametrize(
    "explicit_cwd", [False, True], ids=["omitted-cwd", "explicit-cwd"]
)
def test_run_module_terminal_cwd(tmp_path, run, explicit_cwd):
    module_dir = tmp_path / "module"
    module_dir.mkdir()
    module = module_dir / "terminal_cwd_test.py"
    module.write_text("import os\nprint(os.getcwd())\n", encoding="utf-8")

    explicit_cwd_path = tmp_path / "cwd"
    explicit_cwd_path.mkdir()
    cwd = str(explicit_cwd_path) if explicit_cwd else None
    expected_cwd = cwd if cwd is not None else os.getcwd()

    with debug.Session() as session:
        session.config["redirectOutput"] = True
        with run(session, targets.Module(str(module)), cwd=cwd):
            pass

    assert session.output("stdout").splitlines() == [expected_cwd]
    assert session.exit_code == 0
    (request,) = session.all_occurrences_of(timeline.Request("runInTerminal"))
    assert request.arguments.get("cwd") == (cwd if cwd is not None else "")


@pytest.mark.parametrize("run", runners.all_launch)
@pytest.mark.parametrize("target", targets.all)
def test_nodebug(pyfile, run, target):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.receive()  # @ bp1
        print("ok")  # @ bp2

    with debug.Session() as session:
        session.config["noDebug"] = True
        session.config["redirectOutput"] = True

        backchannel = session.open_backchannel()
        run(session, target(code_to_debug))

        with pytest.raises(messaging.MessageHandlingError):
            session.set_breakpoints(code_to_debug, all)

        backchannel.send(None)

        # Breakpoint shouldn't be hit.
        pass

    assert "ok" in session.output("stdout")


@pytest.mark.parametrize("run", runners.all_launch)
def test_nodebug_immediate_output(pyfile, run):
    @pyfile
    def code_to_debug():
        print("no-debug-complete")

    with debug.Session() as session:
        session.config["noDebug"] = True
        session.config["redirectOutput"] = True
        run(session, targets.Program(code_to_debug))
    assert session.output("stdout") == "no-debug-complete\n"


@pytest.mark.skipif(sys.platform == "win32", reason="sudo not available on Windows")
@pytest.mark.parametrize("run", runners.all_launch)
def test_sudo(pyfile, tmpdir, run, target):
    # Since the test can't rely on sudo being allowed for the user, create a dummy
    # sudo script that doesn't actually elevate, but sets an environment variable
    # that can be checked in the debuggee.
    sudo = tmpdir / "sudo"
    sudo.write(
        """#!/bin/sh
        if [ "$1" = "-E" ]; then shift; fi
        exec env DEBUGPY_SUDO=1 "$@"
        """
    )
    os.chmod(sudo.strpath, 0o777)

    @pyfile
    def code_to_debug():
        import os

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(os.getenv("DEBUGPY_SUDO", "0"))

    with debug.Session() as session:
        session.config["sudo"] = True
        session.spawn_adapter.env["PATH"] = session.spawn_debuggee.env["PATH"] = (
            tmpdir.strpath + ":" + os.environ["PATH"]
        )

        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            pass

        # The "runInTerminal" request sent by the adapter to spawn the launcher,
        # if any, shouldn't be using sudo.
        assert all(
            "sudo" not in req.arguments["args"]
            for req in session.all_occurrences_of(timeline.Request("runInTerminal"))
        )

        # The launcher, however, should use our dummy sudo to spawn the debuggee,
        # and the debuggee should report the environment variable accordingly.
        assert backchannel.receive() == "1"


def make_custompy(tmpdir, id=""):
    if sys.platform == "win32":
        custompy = tmpdir / ("custompy" + id + ".cmd")
        script = """@echo off
            set DEBUGPY_CUSTOM_PYTHON=<id>;%DEBUGPY_CUSTOM_PYTHON%
            <python> %*
            """
    else:
        custompy = tmpdir / ("custompy" + id + ".sh")
        script = """#!/bin/sh
            env "DEBUGPY_CUSTOM_PYTHON=<id>;$DEBUGPY_CUSTOM_PYTHON" <python> "$@"
            """

    script = script.replace("<id>", id)
    script = script.replace("<python>", sys.executable)
    custompy.write(script)
    os.chmod(custompy.strpath, 0o777)

    return custompy.strpath


@pytest.mark.parametrize("run", runners.all_launch)
@pytest.mark.parametrize(
    "debuggee_custompy,launcher_custompy",
    [("launcher", None), (None, "debuggee"), ("launcher", "debuggee")],
    ids=["debuggee-only", "launcher-only", "both"],
)
def test_custom_python(
    pyfile, tmpdir, run, target, debuggee_custompy, launcher_custompy
):
    @pyfile
    def code_to_debug():
        import os

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send(os.getenv("DEBUGPY_CUSTOM_PYTHON"))

    expected = ""
    if debuggee_custompy:
        debuggee_custompy = make_custompy(tmpdir, "debuggee")
        expected += "debuggee;"
    if launcher_custompy:
        launcher_custompy = make_custompy(tmpdir, "launcher")
        expected += "launcher;"
    else:
        # If "python" is set, it also becomes the default for "debugLauncherPython"
        expected *= 2

    with debug.Session() as session:
        session.config.pop("python", None)
        if launcher_custompy:
            session.config["debugLauncherPython"] = launcher_custompy
        if debuggee_custompy:
            session.config["python"] = debuggee_custompy

        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            pass

        assert backchannel.receive() == expected


@pytest.fixture(scope="module")
def _warm_optimized_bytecode():
    # Cold `-O` launches under `-X frozen_modules=off` compile ~160 stdlib and
    # debugpy `.opt-1.pyc` files, which can exceed PROCESS_SPAWN_TIMEOUT on
    # I/O-contended Windows CI runners (#549). Warm them once outside that budget.
    env = os.environ.copy()
    for key in list(env):
        if key.upper() in {
            "PYTHONOPTIMIZE",
            "PYTHONDONTWRITEBYTECODE",
            "DEBUGPY_TEST_BACKCHANNEL_PORT",
        }:
            env.pop(key, None)
    env["DEBUGPY_TEST_SESSION_ID"] = "0"
    pythonpath_key = debug_session._find_pythonpath_key(env) or "PYTHONPATH"
    existing = env.get(pythonpath_key, "")
    pythonpath = (
        debug_session.DEBUGGEE_PYTHONPATH.strpath + os.path.pathsep + existing
        if existing
        else debug_session.DEBUGGEE_PYTHONPATH.strpath
    )
    env[pythonpath_key] = debug_session._append_pythonpath_entry(
        pythonpath, debug_session._debugpy_source_pythonpath()
    )

    cmd = [sys.executable, "-O"]
    if sys.version_info[:2] >= (3, 11):
        cmd += ["-X", "frozen_modules=off"]
    cmd += [
        "-c",
        (
            "import debugpy.__main__, debugpy.server.cli, debugpy.server.api, "
            "debugpy.server.subprocess, debugpy.server.tracing.settrace_engine, "
            "debuggee, debuggee.backchannel, runpy; "
            "debugpy.server.subprocess.patch_exec_functions()"
        ),
    ]
    try:
        subprocess.run(
            cmd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=120,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        log.swallow_exception("Failed to warm optimized bytecode:")


@pytest.mark.usefixtures("_warm_optimized_bytecode")
@pytest.mark.parametrize("run", runners.all_launch)
@pytest.mark.parametrize("python_args", [None, "-B"])
@pytest.mark.parametrize("python", [None, "custompy", "custompy,-O"])
@pytest.mark.parametrize("python_key", ["python", "pythonPath"])
def test_custom_python_args(
    pyfile, tmpdir, run, target, python_key, python, python_args, monkeypatch
):
    # This test infers the expected values of sys.flags.optimize and
    # sys.flags.dont_write_bytecode purely from the explicit interpreter
    # arguments (-O / -B). Those flags can also be set via the environment
    # (PYTHONOPTIMIZE / PYTHONDONTWRITEBYTECODE), which the debuggee inherits -
    # e.g. on distro package builds that set PYTHONDONTWRITEBYTECODE=1, causing
    # spurious failures (gh-1242). Clear them so the only source of these flags
    # is the interpreter arguments under test.
    monkeypatch.delenv("PYTHONOPTIMIZE", raising=False)
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)

    @pyfile
    def code_to_debug():
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send([sys.flags.optimize, sys.flags.dont_write_bytecode])

    custompy = make_custompy(tmpdir)
    python = [] if python is None else python.split(",")
    python = [(custompy if arg == "custompy" else arg) for arg in python]
    python_args = [] if python_args is None else python_args.split(",")
    python_cmd = (python if len(python) else [sys.executable]) + python_args

    with debug.Session() as session:
        session.config.pop("python", None)
        session.config.pop("pythonPath", None)
        if len(python):
            session.config[python_key] = python[0] if len(python) == 1 else python
        if len(python_args):
            session.config["pythonArgs"] = python_args

        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            pass

        assert backchannel.receive() == ["-O" in python_cmd, "-B" in python_cmd]


@pytest.mark.parametrize("run", [runners.all_launch[0]])
def test_unicode_dir(tmpdir, run, target):
    unicode_chars = "á"

    directory = os.path.join(str(tmpdir), unicode_chars)
    os.makedirs(directory)

    code_to_debug = os.path.join(directory, "experiment.py")
    with open(code_to_debug, "wb") as stream:
        stream.write(
            b"""
import debuggee
from debuggee import backchannel

debuggee.setup()
backchannel.send('ok')
"""
        )

    with debug.Session() as session:
        backchannel = session.open_backchannel()
        with run(session, target(code_to_debug)):
            pass

        received = backchannel.receive()
        assert received == "ok"


def test_slow_integrated_terminal_launch_succeeds(pyfile):
    @pyfile
    def code_to_debug():
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        backchannel.send("slow-shell-ok")

    spawn_threads = []

    with debug.Session() as session:
        session.capabilities["supportsProgressReporting"] = True
        session.ignore_unobserved.extend(
            [
                timeline.Event("progressStart"),
                timeline.Event("progressEnd"),
            ]
        )
        # Use noDebug so a short DEBUGPY_PROCESS_SPAWN_TIMEOUT exercises the
        # terminal launcher wait and progress reporting without starving
        # debug-server startup on slower CI machines.
        session.config["noDebug"] = True
        session.spawn_adapter.env["DEBUGPY_PROCESS_SPAWN_TIMEOUT"] = "0.5"
        session.spawn_adapter.env["DEBUGPY_TERMINAL_SPAWN_TIMEOUT"] = "30"

        orig_run_in_terminal = session.run_in_terminal

        def delayed_run_in_terminal(args, cwd, env):
            # Emulate VS Code's integrated terminal returning shellProcessId
            # while the shell startup profile is still executing before it runs
            # the queued launcher command.
            def spawn_later():
                time.sleep(1.2)
                orig_run_in_terminal(args, cwd, env)

            t = threading.Thread(target=spawn_later, daemon=True)
            t.start()
            spawn_threads.append(t)
            return {"shellProcessId": os.getpid()}

        session.run_in_terminal = delayed_run_in_terminal

        backchannel = session.open_backchannel()
        runners.launch["integratedTerminal"](session, targets.Program(code_to_debug))

        assert backchannel.receive() == "slow-shell-ok"

    for t in spawn_threads:
        t.join(5)

    start_events = session.all_occurrences_of(timeline.Event("progressStart"))
    end_events = session.all_occurrences_of(timeline.Event("progressEnd"))
    assert len(start_events) == 1
    assert len(end_events) == 1
    assert start_events[0].body["cancellable"] is True
    assert end_events[0].body["progressId"] == start_events[0].body["progressId"]


@pytest.mark.parametrize("failure", ["timeout", "run_in_terminal_error"])
def test_integrated_terminal_launch_failures(pyfile, failure):
    @pyfile
    def code_to_debug():
        pass

    with debug.Session() as session:
        session.expected_exit_code = None
        session.config["console"] = "integratedTerminal"
        session.config["program"] = str(code_to_debug)
        session.config["terminalLaunchTimeout"] = 0.8 if failure == "timeout" else 30

        if failure == "timeout":
            session.run_in_terminal = lambda args, cwd, env: {
                "shellProcessId": os.getpid()
            }
            expected = "Timed out waiting for launcher to connect"
        else:

            def fail_terminal(args, cwd, env):
                raise RuntimeError("terminal unavailable")

            session.run_in_terminal = fail_terminal
            expected = "terminal unavailable"

        session.spawn_adapter()
        session.expect_server_socket()
        started = time.monotonic()
        with pytest.raises(messaging.MessageHandlingError, match=expected):
            session.request("launch", session.config)
        elapsed = time.monotonic() - started
        if failure == "run_in_terminal_error":
            assert elapsed < 5.0


def test_integrated_terminal_launch_cancel(pyfile):
    @pyfile
    def code_to_debug():
        pass

    with debug.Session() as session:
        session.expected_exit_code = None
        session.capabilities["supportsProgressReporting"] = True
        session.ignore_unobserved.append(timeline.Event("progressEnd"))
        session.spawn_adapter.env["DEBUGPY_PROCESS_SPAWN_TIMEOUT"] = "0.2"
        session.config["console"] = "integratedTerminal"
        session.config["program"] = str(code_to_debug)
        session.config["terminalLaunchTimeout"] = 30
        session.run_in_terminal = lambda args, cwd, env: {"shellProcessId": os.getpid()}

        session.spawn_adapter()
        session.expect_server_socket()
        started = time.monotonic()
        launch_req = session.send_request("launch", session.config)

        progress_start = session.wait_for_next_event("progressStart")
        assert progress_start["cancellable"] is True
        progress_id = progress_start["progressId"]

        cancel_req = session.send_request("cancel", {"progressId": progress_id})

        with pytest.raises(messaging.MessageHandlingError, match="cancelled"):
            launch_req.wait_for_response()

        assert cancel_req.wait_for_response().body == {}
        assert time.monotonic() - started < 5.0

    end_events = session.all_occurrences_of(timeline.Event("progressEnd"))
    assert len(end_events) == 1
    assert end_events[0].body["progressId"] == progress_id
