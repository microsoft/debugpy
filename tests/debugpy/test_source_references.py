# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import sys
import zipfile

import pytest

from debugpy.common import messaging
from tests import debug, timeline
from tests.debug import runners, targets
from tests.debugpy.test_source_mapping import assert_runtime


FILENAME = "<source-reference-cell>"
CONTENT = "import debugpy\ndebugpy.breakpoint()\nvalue = 40\nvalue += 2\nprint(value)\n"


def source_events(session, reference, count):
    session.timeline.wait_until(
        lambda: (
            len(
                [
                    event
                    for event in session.all_events("loadedSource")
                    if event["source"].get("sourceReference") == reference
                ]
            )
            >= count
        ),
        freeze=True,
    )
    session.timeline.observe_all(timeline.Event("loadedSource"))
    return [
        event["reason"]
        for event in session.all_events("loadedSource")
        if event["source"].get("sourceReference") == reference
    ]


@pytest.mark.parametrize("run", [runners.launch, runners.attach_connect["cli"]])
def test_zip_imported_module_source(pyfile, tmpdir, run, tracing_backend):
    archive_path = tmpdir / "application.zip"
    content = "# coding: latin-1\n\nimport debugpy\ndebugpy.breakpoint()\nx = '\u00e9'\nprint(x == chr(233))\n"
    with zipfile.ZipFile(str(archive_path), "w") as archive:
        archive.writestr("archived_module.py", content.encode("latin-1"))

    @pyfile
    def driver():
        import importlib
        import sys
        import debuggee

        debuggee.setup()
        sys.path.insert(0, sys.argv[1])
        importlib.import_module("archived_module")

    with debug.Session() as session:
        session.config["subProcess"] = False
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        with run(session, targets.Program(driver, args=[archive_path])):
            pass
        stop = session.wait_for_stop("breakpoint")
        source = stop.frames[0]["source"]
        reference = source["sourceReference"]
        assert reference > 0
        assert source["path"].endswith("archived_module.py")
        assert session.request("source", {"sourceReference": reference}) == {
            "content": content
        }
        (bp,) = session.request(
            "setBreakpoints", {"source": source, "breakpoints": [{"line": 6}]}
        )["breakpoints"]
        assert bp["verified"]
        session.request_continue()
        stop = session.wait_for_stop("breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        session.request_continue()


def test_deleted_file_source_from_cache(pyfile, tmpdir, tracing_backend):
    path = tmpdir / "removed.py"
    content = "import debugpy\n\ndebugpy.breakpoint()\nanswer = 42\n"
    path.write_text(content, encoding="utf-8")

    @pyfile
    def driver():
        import linecache
        import sys
        from pathlib import Path
        import debuggee

        debuggee.setup()
        filename = sys.argv[1]
        code = compile("".join(linecache.getlines(filename)), filename, "exec")
        Path(filename).unlink()
        exec(code)

    with debug.Session() as session:
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        with runners.launch(session, targets.Program(driver, args=[path])):
            pass
        stop = session.wait_for_stop("breakpoint")
        reference = stop.frames[0]["source"]["sourceReference"]
        assert reference > 0
        assert session.request("source", {"sourceReference": reference}) == {
            "content": content
        }
        session.request_continue()


@pytest.mark.skipif(sys.version_info < (3, 13), reason="Requires the CPython REPL")
def test_repl_interactive_source(pyfile, tracing_backend):
    pytest.importorskip("_pyrepl.console")
    filename = "<python-input-34>"
    content = "def run_input():\n    import debugpy\n    debugpy.breakpoint()\n    return chr(233)\n"

    @pyfile
    def driver():
        import sys
        from _pyrepl.console import InteractiveColoredConsole
        import debuggee

        debuggee.setup()
        filename, text = sys.argv[1:]
        console = InteractiveColoredConsole()
        assert not console.runsource(text, filename=filename)
        assert console.locals["run_input"]() == chr(233)

    with debug.Session() as session:
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        with runners.launch(session, targets.Program(driver, args=[filename, content])):
            pass
        stop = session.wait_for_stop("breakpoint")
        source = stop.frames[0]["source"]
        assert source["name"] == filename
        assert "path" not in source
        assert session.request("source", {"sourceReference": source["sourceReference"]}) == {
            "content": content
        }
        session.request_continue()


@pytest.mark.parametrize("run", [runners.launch, runners.attach_connect["cli"]])
def test_generated_source_breakpoints(pyfile, run, tracing_backend):
    @pyfile
    def driver():
        import linecache
        import sys
        import debuggee

        debuggee.setup()
        filename, content = sys.argv[1:]
        linecache.cache[filename] = (
            len(content),
            None,
            content.splitlines(True),
            filename,
        )
        exec(compile(content, filename, "exec"))

    with debug.Session() as session:
        session.config.update({"justMyCode": False, "subProcess": False})
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        with run(session, targets.Program(driver, args=[FILENAME, CONTENT])):
            pass

        stop = session.wait_for_stop("breakpoint")
        source = stop.frames[0]["source"]
        reference = source["sourceReference"]
        assert reference > 0
        assert "path" not in source
        assert source["name"] == FILENAME
        assert_runtime(
            session, stop, tracing_backend, FILENAME, 3, monitoring_local_line=False
        )
        scopes = session.request("scopes", {"frameId": stop.frame_id})["scopes"]
        local = next(scope for scope in scopes if scope["name"] == "local")
        assert local["source"] == source
        assert session.request("source", {"sourceReference": reference}) == {
            "content": CONTENT
        }
        frames = session.request("stackTrace", {"threadId": stop.thread_id})
        assert frames["stackFrames"][0]["source"] == source
        assert source in session.request("loadedSources", {})["sources"]

        for command, arguments in (
            ("source", {"sourceReference": 0, "source": source}),
            (
                "source",
                {"sourceReference": 2**30, "source": {"path": str(driver)}},
            ),
            (
                "setBreakpoints",
                {
                    "source": {"sourceReference": 2**30, "path": str(driver)},
                    "breakpoints": [],
                },
            ),
        ):
            with pytest.raises(messaging.MessageHandlingError):
                session.request(command, arguments)

        (bp,) = session.request(
            "setBreakpoints",
            {
                "source": {"sourceReference": reference, "path": str(driver)},
                "breakpoints": [{"line": 4}],
            },
        )["breakpoints"]
        assert bp["verified"]
        assert bp["source"] == source
        session.request_continue()
        stop = session.wait_for_stop("breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        assert_runtime(session, stop, tracing_backend, FILENAME, 4)

        # A runtime filename and its reference replace the same breakpoint set.
        (replacement,) = session.request(
            "setBreakpoints",
            {"source": {"path": FILENAME}, "breakpoints": [{"line": 5}]},
        )["breakpoints"]
        assert replacement["verified"]
        session.request_continue()
        stop = session.wait_for_stop("breakpoint")
        assert stop.body["hitBreakpointIds"] == [replacement["id"]]
        assert stop.frames[0]["source"] == source
        session.request(
            "setBreakpoints",
            {"source": {"sourceReference": reference}, "breakpoints": []},
        )
        session.request_continue()
    assert session.captured_stdout().splitlines() == [b"42"]


@pytest.mark.parametrize("resolve_symlinks", [False, True])
def test_unmapped_file_breakpoints(pyfile, tmpdir, tracing_backend, resolve_symlinks):
    @pyfile
    def driver():
        import runpy
        import sys
        import debuggee

        debuggee.setup()
        runpy.run_path(sys.argv[1], run_name="__main__")

    mapped = tmpdir.mkdir("mapped")
    target = mapped / "driver.py"
    driver.copy(target)
    source_file = tmpdir.mkdir("unmapped") / "source.py"
    source_file.write(CONTENT)
    with debug.Session() as session:
        session.config.update(
            {
                "justMyCode": False,
                "subProcess": False,
                "resolveSymlinks": resolve_symlinks,
                "pathMappings": [
                    {
                        "localRoot": str(tmpdir / "client"),
                        "remoteRoot": str(mapped),
                    }
                ],
            }
        )
        with runners.launch(session, targets.Program(target, args=[str(source_file)])):
            pass
        stop = session.wait_for_stop("breakpoint")
        source = stop.frames[0]["source"]
        reference = source["sourceReference"]
        assert reference > 0
        assert session.request("source", {"sourceReference": reference}) == {
            "content": CONTENT,
        }
        frames = session.request("stackTrace", {"threadId": stop.thread_id})
        assert frames["stackFrames"][0]["source"] == source
        (bp,) = session.request(
            "setBreakpoints",
            {
                "source": {"sourceReference": reference, "path": str(target)},
                "breakpoints": [{"line": 4}],
            },
        )["breakpoints"]
        assert bp["verified"]
        assert bp["source"] == source
        session.request_continue()
        stop = session.wait_for_stop("breakpoint")
        assert stop.body["hitBreakpointIds"] == [bp["id"]]
        session.request(
            "setBreakpoints",
            {
                "source": {"path": str(source_file)},
                "breakpoints": [],
            },
        )
        source_file.remove()
        with pytest.raises(
            messaging.MessageHandlingError,
            match="Source unavailable.*Cannot read source",
        ):
            session.request("source", {"sourceReference": reference})
        session.request_continue()
    assert session.captured_stdout().splitlines() == [b"42"]


def test_generated_source_lifecycle(pyfile, tracing_backend):
    @pyfile
    def driver():
        import linecache
        import sys
        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        filename, content = sys.argv[1:]
        for command in ("initial", "changed", "removed", "restored"):
            assert backchannel.receive() == command
            if command == "removed":
                del linecache.cache[filename]
            else:
                text = content if command != "changed" else "# refreshed\n"
                linecache.cache[filename] = (
                    len(text),
                    None,
                    text.splitlines(True),
                    filename,
                )
            backchannel.send(command)
        assert backchannel.receive() == "done"

    with debug.Session() as session:
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        backchannel = session.open_backchannel()
        with runners.launch(session, targets.Program(driver, args=[FILENAME, CONTENT])):
            pass
        reference = None
        for command, reasons in (
            ("initial", ["new"]),
            ("changed", ["new", "changed"]),
            ("removed", ["new", "changed", "removed"]),
            ("restored", ["new", "changed", "removed", "new"]),
        ):
            backchannel.send(command)
            assert backchannel.receive() == command
            sources = session.request("loadedSources", {})["sources"]
            matching = [source for source in sources if source.get("name") == FILENAME]
            if command == "removed":
                assert matching == []
                with pytest.raises(messaging.MessageHandlingError, match="unavailable"):
                    session.request("source", {"sourceReference": reference})
            else:
                (source,) = matching
                if reference is None:
                    reference = source["sourceReference"]
                assert source["sourceReference"] == reference
                text = "# refreshed\n" if command == "changed" else CONTENT
                assert session.request("source", {"sourceReference": reference}) == {
                    "content": text
                }
            session.request("loadedSources", {})
            assert source_events(session, reference, len(reasons)) == reasons
        backchannel.send("done")


def test_unavailable_generated_source(pyfile, tracing_backend):
    @pyfile
    def driver():
        import debuggee

        debuggee.setup()
        exec(
            compile(
                "import debugpy\ndebugpy.breakpoint()\nvalue = 1\n", "<string>", "exec"
            )
        )

    with debug.Session() as session:
        session.ignore_unobserved.append(timeline.Event("loadedSource"))
        with runners.launch(session, targets.Program(driver)):
            pass
        stop = session.wait_for_stop("breakpoint")
        source = stop.frames[0]["source"]
        assert "path" not in source
        assert source["sourceReference"] > 0
        with pytest.raises(messaging.MessageHandlingError, match="unavailable"):
            session.request("source", {"sourceReference": source["sourceReference"]})
        content = "import debugpy\ndebugpy.breakpoint()\nvalue = 1\n"
        entry = (len(content), None, content.splitlines(True), "<string>")
        session.request(
            "evaluate",
            {
                "frameId": stop.frame_id,
                "expression": f"__import__('linecache').cache.__setitem__('<string>', {entry!r})",
            },
        )
        assert session.request(
            "source", {"sourceReference": source["sourceReference"]}
        ) == {
            "content": content,
        }
        assert source_events(session, source["sourceReference"], 2) == [
            "new",
            "changed",
        ]
        session.request_continue()
