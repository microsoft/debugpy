# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import contextlib
import os
import psutil
import pytest
import sys
import threading
import time

import debugpy
import tests
from debugpy.common import messaging
from tests import debug, log, timeline, watchdog
from tests.debug import runners, targets
from tests.patterns import some


if not tests.full:

    @pytest.fixture(params=[runners.launch] + runners.all_attach_socket)
    def run(request):
        return request.param


def expected_subprocess_config(parent_session):
    config = dict(parent_session.config)
    for key in "args", "listen", "postDebugTask", "preLaunchTask", "processId":
        config.pop(key, None)
    for key in "python", "pythonArgs", "pythonPath":
        if key in config:
            config[key] = some.thing
    config.update(
        {
            "name": some.str,
            "request": "attach",
            "subProcessId": some.int,
            "connect": {"host": some.str, "port": some.int},
        }
    )
    return config


@pytest.mark.skipif(
    sys.platform != "win32",
    reason=(
        "multiprocessing 'spawn' on POSIX hangs during subprocess debug attach "
        "(https://github.com/microsoft/ptvsd/issues/1887)"
    ),
)
def test_directory_program_multiprocessing_spawn_auto_attaches(tmpdir):
    directory = tmpdir.mkdir("application")
    directory.join("worker.py").write(
        "def run_child(parent_main_aliases_match):\n"
        "    import multiprocessing\n"
        "    import os\n"
        "    import sys\n"
        "    from debuggee import backchannel\n"
        "\n"
        "    backchannel.send({\n"
        "        'pid': os.getpid(),\n"
        "        'module': __name__,\n"
        "        'start_method': multiprocessing.get_start_method(),\n"
        "        'debugpy_loaded': 'debugpy' in sys.modules,\n"
        "        'parent_main_aliases_match': parent_main_aliases_match,\n"
        "    })\n"
    )
    directory.join("__main__.py").write(
        "import multiprocessing\n"
        "import sys\n"
        "\n"
        "import debuggee\n"
        "from worker import run_child\n"
        "\n"
        "debuggee.setup()\n"
        "\n"
        "if __name__ == '__main__':\n"
        "    parent_main_aliases_match = (\n"
        "        sys.modules['__main__'] is sys.modules.get('__mp_main__')\n"
        "    )\n"
        "    context = multiprocessing.get_context('spawn')\n"
        "    process = context.Process(\n"
        "        target=run_child,\n"
        "        args=(parent_main_aliases_match,),\n"
        "        name='importer-worker',\n"
        "    )\n"
        "    process.start()\n"
        "    process.join()\n"
        "    assert process.exitcode == 0\n"
    )
    program = targets.Program(None)
    program.filename = directory

    with debug.Session() as parent_session:
        backchannel = parent_session.open_backchannel()
        parent_session.config["subProcess"] = True

        with runners.launch["internalConsole"](parent_session, program):
            pass

        child_config = parent_session.wait_for_next_event("debugpyAttach")
        child_config = dict(child_config)
        child_config.pop("isOutputRedirected", None)
        child_config["request"] = "attach"
        parent_session.proceed()

        with debug.Session(child_config) as child_session:
            with child_session.start():
                pass

            report = backchannel.receive()

    assert report == {
        "pid": child_config["subProcessId"],
        "module": "worker",
        "start_method": "spawn",
        "debugpy_loaded": True,
        "parent_main_aliases_match": True,
    }


@pytest.mark.parametrize(
    "start_method",
    ["spawn"] if sys.platform == "win32" else ["spawn", "fork"],
)
def test_multiprocessing(pyfile, target, run, start_method):
    if start_method == "spawn" and sys.platform != "win32":
        pytest.skip(
            "multiprocessing 'spawn' on POSIX hangs during subprocess debug attach "
            "(https://github.com/microsoft/ptvsd/issues/1887)"
        )

    @pyfile
    def code_to_debug():
        import debuggee
        import multiprocessing
        import os
        import sys
        import warnings

        # https://github.com/microsoft/ptvsd/issues/2108
        class Foo(object):
            pass

        def parent(q, a):
            from debuggee import backchannel

            debuggee.setup()

            print("spawning child")
            p = multiprocessing.Process(
                target=child, args=(q, a), name="named-child"
            )
            p.start()
            print("child spawned")

            q.put("foo?")
            foo = a.get()
            assert isinstance(foo, Foo), repr(foo)

            q.put("child_pid?")
            what, child_pid = a.get()
            assert what == "child_pid"
            backchannel.send(child_pid)

            q.put("grandchild_pid?")
            what, grandchild_pid = a.get()
            assert what == "grandchild_pid"
            backchannel.send(grandchild_pid)

            assert backchannel.receive() == "continue"
            q.put("exit!")
            p.join()

        def child(q, a):
            print("entering child")
            assert q.get() == "foo?"
            a.put(Foo())

            assert q.get() == "child_pid?"
            a.put(("child_pid", os.getpid()))

            print("spawning child of child")
            p = multiprocessing.Process(target=grandchild, args=(q, a))
            p.start()
            p.join()

            print("leaving child")

        def grandchild(q, a):
            print("entering grandchild")
            assert q.get() == "grandchild_pid?"
            a.put(("grandchild_pid", os.getpid()))

            assert q.get() == "exit!"
            print("leaving grandchild")

        if __name__ == "__main__":
            start_method = sys.argv[1]
            if start_method == "fork":
                # This test intentionally forks with debugpy threads running.
                # https://github.com/python/cpython/issues/135427
                warnings.filterwarnings(
                    "ignore",
                    message=r".*use of fork\(\) may lead to deadlocks in the child\.",
                    category=DeprecationWarning,
                )
            if start_method != "":
                multiprocessing.set_start_method(start_method)

            q = multiprocessing.Queue()
            a = multiprocessing.Queue()
            try:
                parent(q, a)
            finally:
                q.close()
                a.close()

    with debug.Session() as parent_session:
        parent_backchannel = parent_session.open_backchannel()

        with run(parent_session, target(code_to_debug, args=[start_method])):
            pass

        expected_child_config = expected_subprocess_config(parent_session)
        child_config = parent_session.wait_for_next_event("debugpyAttach")
        child_config.pop("isOutputRedirected", None)
        assert child_config == expected_child_config
        assert child_config["name"] == "named-child [{0}]".format(
            child_config["subProcessId"]
        )
        parent_session.proceed()

        with debug.Session(child_config) as child_session:
            with child_session.start():
                pass
            assert child_session.all_events("process")[-1]["name"] == "named-child"

            expected_grandchild_config = expected_subprocess_config(child_session)
            grandchild_config = child_session.wait_for_next_event("debugpyAttach")
            grandchild_config.pop("isOutputRedirected", None)
            assert grandchild_config == expected_grandchild_config

            with debug.Session(grandchild_config) as grandchild_session:
                with grandchild_session.start():
                    pass

                parent_backchannel.send("continue")


@pytest.mark.skipif(sys.platform == "win32", reason="Requires POSIX forkserver")
def test_multiprocessing_forkserver_stepping(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee
        import multiprocessing
        import os

        def child(queue):
            marker = 1  # @bp
            marker += 1  # @step
            queue.put((os.getpid(), os.getppid(), marker))

        if __name__ == "__main__":
            from debuggee import backchannel
            from multiprocessing import forkserver

            debuggee.setup()
            # Fresh helpers inherit warnings-as-errors and debugger threads.
            os.environ["PYTHONWARNINGS"] = "error,ignore:This process:DeprecationWarning"
            context = multiprocessing.get_context("forkserver")
            queue = context.Queue()
            forkserver.ensure_running()
            backchannel.send(forkserver._forkserver._forkserver_pid)
            try:
                process = context.Process(target=child, args=(queue,))
                process.start()
                process.join()
                assert process.exitcode == 0
                backchannel.send(queue.get())
            finally:
                queue.close()
                queue.join_thread()

    with debug.Session() as parent_session, contextlib.ExitStack() as sessions:
        backchannel = parent_session.open_backchannel()
        with run(parent_session, target(code_to_debug)):
            pass
        parent_session.proceed()
        server_pid = backchannel.receive()
        forkserver_session = None

        # Both helpers need configuration, but can connect in either order.
        parent_session.timeline.wait_until(
            lambda: len(parent_session.all_events("debugpyAttach")) >= 2,
            freeze=True,
        )
        helper_configs = parent_session.all_events("debugpyAttach")
        assert len(helper_configs) == 2
        parent_session.proceed()
        for config in helper_configs:
            config.pop("isOutputRedirected", None)
            helper_session = sessions.enter_context(debug.Session(config))
            with helper_session.start():
                pass
            helper_session.proceed()
            if config["subProcessId"] == server_pid:
                forkserver_session = helper_session

        assert forkserver_session is not None
        # The worker can connect before helper startup advances the timeline cursor.
        child_config = forkserver_session.timeline.wait_until_realized(
            timeline.Event("debugpyAttach"), freeze=True
        ).body
        forkserver_session.proceed()
        child_config.pop("isOutputRedirected", None)
        child_session = sessions.enter_context(debug.Session(child_config))
        with child_session.start():
            child_session.set_breakpoints(code_to_debug, ["bp"])
        stop = child_session.wait_for_stop(
            expected_frames=[some.dap.frame(code_to_debug, "bp")]
        )
        child_session.request("next", {"threadId": stop.thread_id})
        child_session.wait_for_stop(
            "step", expected_frames=[some.dap.frame(code_to_debug, "step")]
        )
        child_session.request_continue()

        assert backchannel.receive() == [child_config["subProcessId"], server_pid, 2]


@pytest.mark.skipif(
    sys.platform == "win32", reason="os.fork() is not available on Windows"
)
def test_fork_stepping(pyfile, target, run):
    """A debugger attached to a forked child must be able to step.

    Regression test for https://github.com/microsoft/debugpy/pull/1921: after
    fork() the child inherited stale per-thread tracking state from the parent
    (the child's main thread reuses the parent's thread ident), so the child
    would fail to suspend/step correctly. The child must reset that state.
    """

    @pyfile
    def code_to_debug():
        import debuggee
        import os
        import warnings

        debuggee.setup()

        def child():
            x = 1  # @bp
            y = 2  # @step
            print(x, y)

        # This test intentionally forks with debugpy threads running.
        # https://github.com/python/cpython/issues/135427
        warnings.filterwarnings(
            "ignore",
            message=r".*use of fork\(\) may lead to deadlocks in the child\.",
            category=DeprecationWarning,
        )
        pid = os.fork()
        if pid == 0:
            try:
                child()
            finally:
                os._exit(0)
        else:
            os.waitpid(pid, 0)

    with debug.Session() as parent_session:
        with run(parent_session, target(code_to_debug)):
            pass

        child_config = parent_session.wait_for_next_event("debugpyAttach")
        child_config.pop("isOutputRedirected", None)
        parent_session.proceed()

        with debug.Session(child_config) as child_session:
            with child_session.start():
                child_session.set_breakpoints(code_to_debug, ["bp"])

            stop = child_session.wait_for_stop(
                expected_frames=[some.dap.frame(code_to_debug, "bp")]
            )

            child_session.request("next", {"threadId": stop.thread_id})
            child_session.wait_for_stop(
                "step",
                expected_frames=[some.dap.frame(code_to_debug, "step")],
            )

            child_session.request_continue()


@pytest.mark.skipif(
    sys.platform == "win32", reason="os.fork() is not available on Windows"
)
@pytest.mark.parametrize("with_breakpoint", [False, True])
def test_multiprocessing_fork_pool_with_non_exiting_sigterm(pyfile, with_breakpoint):
    """Forked multiprocessing.Pool workers must not deadlock on Pool.__exit__
    when the parent has a non-exiting SIGTERM handler (e.g. Streamlit/uvicorn)
    and subProcess auto-attach is enabled (#416).
    """

    @pyfile
    def code_to_debug():
        import debuggee
        import multiprocessing
        import signal
        import warnings
        from debuggee import backchannel

        debuggee.setup()

        def _handle_sigterm(signum, frame):
            # Intentionally non-exiting, matching web servers like Streamlit/uvicorn.
            pass

        def square(x):
            result = x * x  # @bp
            return result

        if __name__ == "__main__":
            warnings.filterwarnings(
                "ignore",
                message=r".*use of fork\(\) may lead to deadlocks in the child\.",
                category=DeprecationWarning,
            )
            signal.signal(signal.SIGTERM, _handle_sigterm)
            ctx = multiprocessing.get_context("fork")
            results = []
            for _ in range(3):
                with ctx.Pool(5) as pool:
                    results.append(pool.map(square, [1, 2, 3]))
            with ctx.Pool(2) as pool:
                results.append(pool.map(square, [1, 2, 3, 4], chunksize=1))
            backchannel.send(results)

    state_lock = threading.Lock()
    attach_threads = []
    bp_hits = []
    errors = []

    def attach_child(child_config):
        try:
            with debug.Session(child_config) as child_session:
                child_session.config.normalize()
                child_session.connect_to_adapter(
                    (
                        child_session.config["connect"]["host"],
                        child_session.config["connect"]["port"],
                    )
                )
                start_request = child_session.send_request(
                    "attach", child_session.config
                )
                child_session.timeline.wait_until_realized(
                    timeline.Event("initialized") | timeline.Response(start_request),
                    freeze=True,
                )
                if start_request.response is not None:
                    # An idle worker can receive its shutdown sentinel and exit
                    # before attach arrives; the adapter finalizes it cleanly.
                    start_request.response.result
                    child_session.exit_code_unavailable = (
                        "Idle pool worker exited before attach completed."
                    )
                    child_session.timeline.unfreeze()
                    return

                child_session.timeline.unfreeze()
                if with_breakpoint:
                    child_session.set_breakpoints(code_to_debug, ["bp"])
                    child_session.timeline.unfreeze()
                child_session.request("configurationDone", freeze=False)
                start_request.wait_for_response(freeze=False)
                occ = child_session.timeline.wait_until_realized(
                    timeline.Event("process") | timeline.Event("terminated"),
                    freeze=True,
                )
                if occ.event == "terminated":
                    child_session.exit_code_unavailable = (
                        "Idle pool worker exited before process event."
                    )
                    child_session.timeline.unfreeze()
                    return
                child_session.timeline.unfreeze()

                if with_breakpoint:
                    handled_stops = 0
                    while True:
                        child_session.timeline.wait_until(
                            lambda: (
                                len(
                                    child_session.timeline.all_occurrences_of(
                                        timeline.Event("stopped")
                                    )
                                )
                                > handled_stops
                                or bool(child_session.all_events("terminated"))
                            ),
                            freeze=True,
                        )
                        stops = child_session.timeline.all_occurrences_of(
                            timeline.Event("stopped")
                        )
                        if len(stops) > handled_stops:
                            occ = stops[handled_stops]
                            handled_stops += 1
                            child_session.observe(occ)
                            if occ.body.get("reason") == "breakpoint":
                                with state_lock:
                                    bp_hits.append(child_config["subProcessId"])
                                child_session.request_continue()
                            else:
                                child_session.timeline.unfreeze()
                        else:
                            child_session.timeline.unfreeze()
                            break
        except Exception as exc:
            with state_lock:
                errors.append(exc)

    with debug.Session() as parent_session:
        parent_session.config["subProcess"] = True
        backchannel = parent_session.open_backchannel()

        def accept_children():
            handled_count = 0
            try:
                while True:
                    parent_session.timeline.wait_until(
                        lambda: (
                            len(parent_session.all_events("debugpyAttach"))
                            > handled_count
                            or bool(parent_session.all_events("terminated"))
                        ),
                        freeze=True,
                    )
                    events = parent_session.all_events("debugpyAttach")
                    new_configs = events[handled_count:]
                    handled_count = len(events)
                    terminated = bool(parent_session.all_events("terminated"))
                    parent_session.timeline.unfreeze()

                    for config in new_configs:
                        child_config = dict(config)
                        child_config.pop("isOutputRedirected", None)
                        child_config["request"] = "attach"
                        thread = threading.Thread(
                            target=attach_child, args=(child_config,), daemon=True
                        )
                        with state_lock:
                            attach_threads.append(thread)
                        thread.start()

                    if terminated:
                        break
            except Exception as exc:
                with state_lock:
                    errors.append(exc)

        with runners.launch["internalConsole"](
            parent_session, targets.Program(code_to_debug)
        ):
            pass
        parent_session.proceed()

        accepter = threading.Thread(target=accept_children, daemon=True)
        accepter.start()
        results = backchannel.receive()

        accepter.join(timeout=30)
        assert not accepter.is_alive()
        with state_lock:
            threads = list(attach_threads)
        for thread in threads:
            thread.join(timeout=30)
            assert not thread.is_alive()

    assert errors == []
    assert results == [[1, 4, 9], [1, 4, 9], [1, 4, 9], [1, 4, 9, 16]]
    assert 4 <= len(threads) <= 11
    if with_breakpoint:
        assert len(bp_hits) == 13
        assert max(bp_hits.count(pid) for pid in set(bp_hits)) >= 2


@pytest.mark.parametrize("subProcess", [True, False, None])
@pytest.mark.parametrize("method", ["startDebugging", "debugpyAttach", ""])
def test_subprocess(pyfile, target, run, subProcess, method):
    @pyfile
    def child():
        import os
        import sys

        assert "debugpy" in sys.modules

        import debugpy
        from debuggee import backchannel

        backchannel.send(os.getpid())
        backchannel.send(debugpy.__file__)
        backchannel.send(sys.argv)
        if debugpy.is_client_connected():
            # Keep the parent alive until its socket inventory has been checked.
            assert backchannel.receive() == "continue"

    @pyfile
    def parent():
        import debuggee
        import os
        import subprocess
        import sys

        debuggee.setup()
        argv = [sys.executable, sys.argv[1], "--arg1", "--arg2", "--arg3"]
        env = os.environ.copy()
        process = subprocess.Popen(
            argv,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        # Use communicate() rather than wait(): it drains stdout/stderr while
        # waiting and closes the pipes afterwards. A bare wait() with piped
        # stdout/stderr deadlocks if the (debugger-attached) child fills the OS
        # pipe buffer, since nothing is reading the other end.
        process.communicate()

    with debug.Session() as parent_session:
        backchannel = parent_session.open_backchannel()

        if method:
            parent_session.capabilities["supportsStartDebuggingRequest"] = (method == "startDebugging")
        parent_session.config["preLaunchTask"] = "doSomething"
        parent_session.config["postDebugTask"] = "doSomethingElse"
        if subProcess is not None:
            parent_session.config["subProcess"] = subProcess

        with run(parent_session, target(parent, args=[child])):
            pass

        if subProcess is False:
            return

        expected_child_config = expected_subprocess_config(parent_session)
        
        if method == "startDebugging":
            subprocess_request = parent_session.timeline.wait_for_next(timeline.Request("startDebugging"))
            child_config = subprocess_request.arguments("configuration", dict)
            del expected_child_config["request"]
        else:
            child_config = parent_session.wait_for_next_event("debugpyAttach")

        child_config = dict(child_config)
        child_config.pop("isOutputRedirected", None)
        assert child_config == expected_child_config
        child_config["request"] = "attach"

        parent_socket_events = parent_session.all_events("debugpySockets")
        parent_session.proceed()

        with debug.Session(child_config) as child_session:
            with child_session.start():
                pass

            assert child_session.all_events("debugpySockets") == parent_socket_events[-1:]
            with parent_session.timeline.frozen():
                assert parent_session.all_events("debugpySockets") == parent_socket_events

            child_pid = backchannel.receive()
            assert child_pid == child_config["subProcessId"]
            assert str(child_pid) in child_config["name"]

            debugpy_file = backchannel.receive()
            assert os.path.normcase(os.path.abspath(debugpy_file)) == os.path.normcase(
                os.path.abspath(debugpy.__file__)
            )

            child_argv = backchannel.receive()
            assert child_argv == [child, "--arg1", "--arg2", "--arg3"]
            backchannel.send("continue")

        assert child_session.exit_code_unavailable is not None
        assert child_session.all_events("exited") == []


@pytest.mark.skipif(
    not hasattr(os, "posix_spawnp"),
    reason="os.posix_spawnp is not available on this platform",
)
def test_subprocess_posix_spawnp(pyfile, target, run):
    """A Python subprocess launched via os.posix_spawnp must be auto-attached.

    debugpy enables subprocess debugging by injecting a sitecustomize bootstrap
    onto PYTHONPATH along with DEBUGPY_SUBPROCESS_* environment variables, which
    the child inherits regardless of which syscall launched it. This is a
    regression test for parity with upstream debugpy#1885, which had to
    special-case os.posix_spawnp because pydevd patches each spawn variant
    individually; debugpy2's environment-based bootstrap covers posix_spawnp for
    free.
    """

    @pyfile
    def child():
        import os
        import sys

        assert "debugpy" in sys.modules

        from debuggee import backchannel

        backchannel.send(os.getpid())

    @pyfile
    def parent():
        import debuggee
        import os
        import sys

        debuggee.setup()
        argv = [sys.executable, sys.argv[1]]
        env = os.environ.copy()
        pid = os.posix_spawnp(sys.executable, argv, env)
        os.waitpid(pid, 0)

    with debug.Session() as parent_session:
        backchannel = parent_session.open_backchannel()

        with run(parent_session, target(parent, args=[child])):
            pass

        child_config = parent_session.wait_for_next_event("debugpyAttach")
        child_config = dict(child_config)
        child_config.pop("isOutputRedirected", None)
        child_config["request"] = "attach"

        parent_session.proceed()

        with debug.Session(child_config) as child_session:
            with child_session.start():
                pass

            child_pid = backchannel.receive()
            assert child_pid == child_config["subProcessId"]


@pytest.mark.parametrize("run", runners.all_launch)
def test_subprocess_module_launch(pyfile, target, run):
    """A child launched via `python -m <module>` must resolve and auto-attach.

    Regression for upstream debugpy#1997 / #2002: pydevd rewrote the child
    command line to recompute the module's full name (pkgutil.get_loader), which
    broke module resolution on Python 3.14 ("No module named ..."). debugpy2
    debugs children purely through inherited environment (a sitecustomize
    bootstrap prepended to PYTHONPATH plus DEBUGPY_SUBPROCESS_* vars) and never
    rewrites the child's `-m` command line, so the child resolves its module
    exactly as it would outside the debugger.
    """

    @pyfile
    def child():
        import os
        import sys

        assert "debugpy" in sys.modules

        from debuggee import backchannel

        backchannel.send(os.getpid())
        backchannel.send("child ran as module")

    @pyfile
    def parent():
        import debuggee
        import os
        import subprocess
        import sys

        debuggee.setup()
        child_path = sys.argv[1]
        module_dir = os.path.dirname(child_path)
        module_name = os.path.splitext(os.path.basename(child_path))[0]
        env = os.environ.copy()
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            module_dir + (os.pathsep + existing if existing else "")
        )
        argv = [sys.executable, "-m", module_name]
        process = subprocess.Popen(
            argv,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        _, err = process.communicate()
        # Surface child failures (e.g. "No module named ...") in the assertion.
        assert process.returncode == 0, err.decode("utf-8", "replace")

    with debug.Session() as parent_session:
        backchannel = parent_session.open_backchannel()
        parent_session.config["subProcess"] = True

        with run(parent_session, target(parent, args=[child])):
            pass

        child_config = parent_session.wait_for_next_event("debugpyAttach")
        child_config = dict(child_config)
        child_config.pop("isOutputRedirected", None)
        child_config["request"] = "attach"

        parent_session.proceed()

        with debug.Session(child_config) as child_session:
            with child_session.start():
                pass

            child_pid = backchannel.receive()
            assert child_pid == child_config["subProcessId"]
            assert backchannel.receive() == "child ran as module"


@pytest.mark.skipif(
    sys.platform == "win32", reason="shebang execution is POSIX-only"
)
@pytest.mark.parametrize("run", runners.all_launch)
def test_subprocess_shebang_script(pyfile, target, run):
    """A script subprocess launched directly via its shebang must auto-attach.

    Regression for upstream debugpy#1929: pydevd only patched a child's command
    line when argv[0] looked like a Python interpreter ("python"/"jython"/
    "pypy"), so a script executed directly through its shebang (e.g. a console
    entry point in .venv/bin, or a uv_build-generated wrapper) was never
    debugged ("Process is not python, returning."). debugpy2 enables subprocess
    debugging purely through inherited environment (a sitecustomize bootstrap on
    PYTHONPATH plus DEBUGPY_SUBPROCESS_* vars), so the interpreter the shebang
    spawns is auto-attached regardless of argv[0].
    """

    @pyfile
    def child():
        import os
        import sys

        assert "debugpy" in sys.modules

        from debuggee import backchannel

        backchannel.send(os.getpid())
        backchannel.send("shebang child ran")

    @pyfile
    def parent():
        import debuggee
        import os
        import stat
        import subprocess
        import sys

        debuggee.setup()

        # Build a shebang-executable copy of the child script, then run it
        # *directly* - argv[0] is the script itself, not "python".
        child_src = sys.argv[1]
        shebang_script = child_src + ".command"
        with open(child_src) as f:
            body = f.read()
        with open(shebang_script, "w") as f:
            f.write("#!" + sys.executable + "\n")
            f.write(body)
        os.chmod(shebang_script, os.stat(shebang_script).st_mode | stat.S_IEXEC)

        process = subprocess.Popen(
            [shebang_script],
            env=os.environ.copy(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        _, err = process.communicate()
        assert process.returncode == 0, err.decode("utf-8", "replace")

    with debug.Session() as parent_session:
        backchannel = parent_session.open_backchannel()
        parent_session.config["subProcess"] = True

        with run(parent_session, target(parent, args=[child])):
            pass

        child_config = parent_session.wait_for_next_event("debugpyAttach")
        child_config = dict(child_config)
        child_config.pop("isOutputRedirected", None)
        child_config["request"] = "attach"

        parent_session.proceed()

        with debug.Session(child_config) as child_session:
            with child_session.start():
                pass

            child_pid = backchannel.receive()
            assert child_pid == child_config["subProcessId"]
            assert backchannel.receive() == "shebang child ran"


@pytest.mark.parametrize("run", runners.all_launch)
def test_autokill(pyfile, target, run):
    @pyfile
    def child():
        import os
        from debuggee import backchannel

        backchannel.send(os.getpid())
        while True:
            pass

    @pyfile
    def parent():
        import debuggee
        import os
        import subprocess
        import sys

        debuggee.setup()
        argv = [sys.executable, sys.argv[1]]
        env = os.environ.copy()
        subprocess.Popen(
            argv,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ).wait()

    with debug.Session() as parent_session:
        parent_session.expected_exit_code = some.int

        backchannel = parent_session.open_backchannel()
        with run(parent_session, target(parent, args=[child])):
            pass

        child_config = parent_session.wait_for_next_event("debugpyAttach")
        parent_session.proceed()

        with debug.Session(child_config) as child_session:
            with child_session.start():
                pass

            child_pid = backchannel.receive()
            assert child_config["subProcessId"] == child_pid
            child_process = psutil.Process(child_pid)

            parent_session.request("terminate")
            child_session.wait_for_exit()

    log.info("Waiting for child process...")
    child_process.wait()


@pytest.mark.parametrize("run", runners.all_launch)
def test_autokill_nodebug(pyfile, target, run):
    @pyfile
    def child():
        import os
        from debuggee import backchannel

        backchannel.send(os.getpid())
        while True:
            pass

    @pyfile
    def parent():
        import os
        import subprocess
        import sys

        argv = [sys.executable, sys.argv[1]]
        env = os.environ.copy()
        subprocess.Popen(
            argv,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ).wait()

    with debug.Session() as session:
        session.expected_exit_code = some.int
        session.config["noDebug"] = True

        backchannel = session.open_backchannel()
        run(session, target(parent, args=[child]))

        child_pid = backchannel.receive()
        child_process = psutil.Process(child_pid)

        session.request("terminate")

    log.info("Waiting for child process...")
    child_process.wait()


def test_argv_quoting(pyfile, target, run):
    @pyfile
    def args():
        args = [  # noqa
            r"regular",
            r"",
            r"with spaces" r'"quoted"',
            r'" quote at start',
            r'quote at end "',
            r'quote in " the middle',
            r'quotes "in the" middle',
            r"\path with\spaces",
            r"\path\with\terminal\backslash" + "\\",
            r"backslash \" before quote",
        ]

    @pyfile
    def parent():
        import debuggee
        import sys
        import subprocess
        from args import args

        debuggee.setup()
        child = sys.argv[1]
        subprocess.check_call([sys.executable] + [child] + args)

    @pyfile
    def child():
        import sys
        from debuggee import backchannel
        from args import args as expected_args

        backchannel.send(expected_args)

        actual_args = sys.argv[1:]
        backchannel.send(actual_args)

    with debug.Session() as parent_session:
        backchannel = parent_session.open_backchannel()

        with run(parent_session, target(parent, args=[child])):
            pass

        child_config = parent_session.wait_for_next_event("debugpyAttach")
        parent_session.proceed()

        with debug.Session(child_config) as child_session:
            with child_session.start():
                pass

            expected_args = backchannel.receive()
            actual_args = backchannel.receive()

            assert expected_args == actual_args


def test_echo_and_shell(pyfile, target, run):
    """
    Checks https://github.com/microsoft/ptvsd/issues/1548
    """

    @pyfile
    def code_to_run():
        import debuggee
        import sys
        import subprocess
        import os

        debuggee.setup()

        if sys.platform == "win32":
            args = ["dir", "-c", "."]
        else:
            args = ["ls", "-c", "-la"]

        p = subprocess.Popen(
            args,
            shell=True,
            stderr=subprocess.STDOUT,
            stdout=subprocess.PIPE,
            cwd=os.path.dirname(os.path.abspath(__file__)),
        )
        stdout, _stderr = p.communicate()
        stdout = stdout.decode("utf-8")

        if "code_to_run.py" not in stdout:
            raise AssertionError(
                'Did not find "code_to_run.py" when listing this dir with subprocess. Contents: %s'
                % (stdout,)
            )

    with debug.Session() as parent_session:
        with run(parent_session, target(code_to_run)):
            pass


@pytest.mark.parametrize("run", runners.all_attach_connect)
@pytest.mark.parametrize("wait", ["wait", ""])
def test_subprocess_unobserved(pyfile, run, target, wait):
    @pyfile
    def child():
        from debuggee import backchannel  # @bp

        backchannel.send("child running")
        backchannel.receive()

    @pyfile
    def parent():
        import debuggee
        import os
        import subprocess
        import sys

        debuggee.setup()
        args = [sys.executable, sys.argv[1]]
        env = os.environ.copy()
        subprocess.Popen(args, env=env).wait()

    with debug.Session() as parent_session:
        backchannel = parent_session.open_backchannel()

        if not wait:
            # The child process should have started running user code as soon as it's
            # spawned, before there is a client connection.
            def before_connect(address):
                assert backchannel.receive() == "child running"

            parent_session.before_connect = before_connect

        with run(parent_session, target(parent, args=[child]), wait=bool(wait)):
            pass

        # The offer can arrive before the parent's "process" event.
        child_config = parent_session.timeline.wait_until_realized(
            timeline.Event("debugpyAttach"), freeze=True
        ).body
        parent_session.proceed()

        with debug.Session(child_config) as child_session:
            with child_session.start():
                child_session.set_breakpoints(child, all)

            if wait:
                # The child process should not have started running user code until
                # there was a client connection, so the breakpoint should be hit.
                child_session.wait_for_stop(
                    expected_frames=[some.dap.frame(child, line="bp")]
                )
                child_session.request_continue()
            else:
                # The breakpoint shouldn't be hit, since that line should have been
                # executed before we attached.
                pass

            backchannel.send("proceed")
            child_session.wait_for_terminated()


def test_subprocess_connects_after_parent_terminates(pyfile, tmp_path):
    @pyfile
    def child():
        from pathlib import Path
        import sys

        from debugpy.server import api

        assert api._startup_adapter is not None, "Child never connected to the adapter"
        Path(sys.argv[1]).touch()

    @pyfile
    def intermediary():
        from pathlib import Path
        import subprocess
        import sys
        import time

        release, child, ran = sys.argv[1:]
        deadline = time.monotonic() + 30
        while not Path(release).exists():
            assert time.monotonic() < deadline, "Child was never released"
            time.sleep(0.01)
        subprocess.check_call([sys.executable, "-Xfrozen_modules=off", child, ran])

    @pyfile
    def parent():
        import subprocess
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        # Delay child startup without letting the intermediary auto-attach itself.
        process = subprocess.Popen(
            [sys.executable, "-S", *sys.argv[1:]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        backchannel.send(process.pid)

    release = tmp_path / "release-child"
    ran = tmp_path / "child-ran"
    program = targets.Program(
        parent, args=[str(p) for p in (intermediary, release, child, ran)]
    )
    with debug.Session() as session:
        session.config["subProcess"] = True
        backchannel = session.open_backchannel()
        with runners.attach_listen["cli"](session, program):
            pass

        process = psutil.Process(backchannel.receive())
        name = f"{session.debuggee_id}-intermediary"
        watchdog.register_spawn(process.pid, name)
        try:
            session.wait_for_terminated()
            release.touch()
            process.wait(timeout=15)
            assert ran.is_file(), "The late subprocess did not run user code"
            assert not session.all_events("debugpyAttach")
        finally:
            if process.is_running():
                for child_process in reversed(process.children(recursive=True)):
                    try:
                        child_process.kill()
                    except psutil.NoSuchProcess:
                        pass
                try:
                    process.kill()
                except psutil.NoSuchProcess:
                    pass
                process.wait(timeout=5)
            watchdog.unregister_spawn(process.pid, name)


@pytest.mark.parametrize("run", runners.all_launch)
@pytest.mark.skipif(
    sys.platform != "win32", reason="job objects are specific to Windows"
)
def test_breakaway_job(pyfile, target, run):
    @pyfile
    def child():
        import os
        from debuggee import backchannel

        backchannel.send(os.getpid())
        backchannel.receive()
        backchannel.send("ok")

    @pyfile
    def parent():
        import debuggee
        import os
        import subprocess
        import sys

        debuggee.setup()
        argv = [sys.executable, sys.argv[1]]
        env = os.environ.copy()
        pipe_in = open(os.devnull, "r")
        pipe_out = open(os.devnull, "w")
        CREATE_BREAKAWAY_FROM_JOB = 0x01000000
        proc = subprocess.Popen(
            argv,
            env=env,
            stdin=pipe_in,
            stdout=pipe_out,
            stderr=pipe_out,
            creationflags=CREATE_BREAKAWAY_FROM_JOB,
        )
        pipe_in.close()
        pipe_out.close()
        proc.wait()

    with debug.Session() as parent_session:
        parent_session.config.update(
            {
                "redirectOutput": False,
                "subProcess": False,
            }
        )
        parent_session.expected_exit_code = some.int
        backchannel = parent_session.open_backchannel()

        with run(parent_session, target(parent, args=[child])):
            pass

        child_pid = backchannel.receive()
        child_process = psutil.Process(child_pid)

        parent_session.request("terminate")
        parent_session.wait_for_exit()

        # child should still be running
        backchannel.send("proceed")
        assert backchannel.receive() == "ok"

    log.info("Waiting for child process...")
    child_process.wait()


@pytest.mark.parametrize("run", runners.all_launch)
@pytest.mark.skipif(
    sys.platform == "win32", reason="os.exec() is specific to POSIX"
)
def test_subprocess_replace(pyfile, target, run):
    @pyfile
    def child():
        import os
        import sys

        assert "debugpy" in sys.modules

        from debuggee import backchannel

        backchannel.send(os.getpid())

    @pyfile
    def parent():
        import debuggee
        import os
        import sys

        debuggee.setup()
        print(f"execl({sys.executable!r}, {sys.argv[1]!r})")
        os.execl(sys.executable, sys.executable, sys.argv[1])

    with debug.Session() as parent_session:
        backchannel = parent_session.open_backchannel()
        with run(parent_session, target(parent, args=[child])):
            pass

        expected_child_config = expected_subprocess_config(parent_session)
        child_config = parent_session.wait_for_next_event("debugpyAttach")
        child_config.pop("isOutputRedirected", None)
        assert child_config == expected_child_config
        parent_session.proceed()

        with debug.Session(child_config) as child_session:
            with child_session.start():
                pass

            child_pid = backchannel.receive()
            assert child_pid == child_config["subProcessId"]
            assert str(child_pid) in child_config["name"]


@pytest.mark.skipif(sys.platform == "win32", reason="os.exec() is specific to POSIX")
@pytest.mark.parametrize(
    "policy",
    [
        "early-ack",
        "claimed-reject",
        "late-rejection",
        "reject",
        "reject-launch",
        "reject-stalled",
        "disconnect",
    ],
)
def test_exec_replacement_handoff(pyfile, tmp_path, policy):
    @pyfile
    def original():
        import debuggee
        import os
        import sys

        debuggee.setup()
        os.execl(sys.executable, sys.executable, "-Xfrozen_modules=off", *sys.argv[1:])

    @pyfile
    def replacement():
        import os
        import sys
        from pathlib import Path

        Path(sys.argv[1]).write_text(str(os.getpid()))  # @replacement

    terminated = threading.Event()

    class DeferredStartSession(debug.Session):
        def _process_request(self, request):
            if request.command == "startDebugging":
                self.timeline.record_request(request, block=False)
                return messaging.NO_RESPONSE
            return super()._process_request(request)

        def _process_event(self, event):
            super()._process_event(event)
            if event.event == "terminated":
                terminated.set()

    marker = tmp_path / "replacement-ran"
    with DeferredStartSession() as old:
        old.capabilities["supportsStartDebuggingRequest"] = True
        old.config["subProcess"] = True
        launch = policy == "reject-launch"
        if launch:
            old.spawn_adapter.env["DEBUGPY_LAUNCHER_DISCONNECT_TIMEOUT"] = "3"
            run = runners.launch["externalTerminal"]
        else:
            old.exit_code_unavailable = "The original is replaced, not exited."
            run = runners.attach_connect["cli"]
        target = targets.Program(original, args=[replacement, str(marker)])
        with run(old, target):
            pass

        offer = old.timeline.wait_until_realized(timeline.Request("startDebugging"))
        assert offer.arguments["request"] == "attach"
        config = dict(offer.arguments["configuration"], request="attach")
        (process,) = old.all_events("process")
        assert config["subProcessId"] == process["systemProcessId"]
        old.proceed()
        assert not marker.exists()

        if policy in ("early-ack", "claimed-reject", "late-rejection"):
            if policy == "early-ack":
                offer.message.respond({})
            time.sleep(2)
            with old.timeline.frozen():
                assert not old.all_events("terminated")
            with debug.Session(config) as new:
                with new.start():
                    new.set_breakpoints(replacement, ["replacement"])
                    if policy == "claimed-reject":
                        offer.message.cant_handle(
                            "Client rejected the offer", silent=True
                        )
                        # A request behind the offer reply fences its adapter callback.
                        old.request("threads", raise_if_failed=False, freeze=False)
                    with old.timeline.frozen():
                        assert not old.all_events("terminated")
                old.wait_for_terminated()
                if policy == "late-rejection":
                    offer.message.cant_handle("Client rejected the offer", silent=True)
                new.wait_for_stop("breakpoint")
                assert not marker.exists()
                new.request_continue()
        elif policy in ("reject", "reject-launch"):
            offer.message.cant_handle("Client rejected the offer", silent=True)
            old.wait_for_terminated()
        elif policy == "reject-stalled":
            # Keep the replacement connected but unable to answer bootstrap requests.
            old.debuggee.suspend()
            try:
                deadline = time.monotonic() + 5
                while old.debuggee.status() != psutil.STATUS_STOPPED:
                    assert time.monotonic() < deadline, "Replacement did not stop"
                    time.sleep(0.01)
                offer.message.cant_handle("Client rejected the offer", silent=True)
                assert terminated.wait(10), (
                    "Old session waited for the stalled replacement"
                )
            finally:
                old.debuggee.resume()
            old.wait_for_terminated()
        else:
            old.disconnect()

        if launch:
            assert old.wait_for_exit() == 0
        else:
            assert old.debuggee.wait(timeout=5) == 0
        assert marker.read_text() == str(config["subProcessId"])


@pytest.mark.skipif(sys.platform == "win32", reason="os.exec() is specific to POSIX")
def test_reattach_after_failed_exec(pyfile, tmp_path):
    @pyfile
    def program():
        import os
        import sys

        import debuggee
        from debuggee import backchannel

        debuggee.setup()
        try:
            os.execl(sys.argv[1], sys.argv[1])
        except FileNotFoundError:
            backchannel.send(os.getpid())
        backchannel.receive()
        marker = True  # @reattached
        assert marker

    with debug.Session() as old:
        old.config["subProcess"] = True
        old.spawn_debuggee.env["DEBUGPY_PROCESS_SPAWN_TIMEOUT"] = "8"
        old.expected_exit_code = None
        backchannel = old.open_backchannel()
        target = targets.Program(program, args=[str(tmp_path / "does-not-exist")])
        with runners.attach_connect["cli"](old, target):
            pass
        assert backchannel.receive() == old.debuggee.pid
        old.disconnect()

        with debug.Session() as new:
            address = old.config["connect"]
            new.expect_server_socket()
            new.connect_to_adapter((address["host"], address["port"]))
            with new.request_attach():
                new.set_breakpoints(program, ["reattached"])
            backchannel.send("continue")
            new.wait_for_stop(
                "breakpoint", expected_frames=[some.dap.frame(program, "reattached")]
            )
            new.request_continue()
        assert old.debuggee.wait(timeout=5) == 0


@pytest.mark.parametrize("run", runners.all_launch)
def test_subprocess_with_parent_pid(pyfile, target, run):
    @pyfile
    def child():
        import sys

        assert "debugpy" in sys.modules

        import debugpy

        assert debugpy  # @bp

    @pyfile
    def parent():
        import debuggee
        import os
        import subprocess
        import sys

        from debugpy.server import cli as debugpy_cli

        debuggee.setup()

        # Running it through a shell is necessary to ensure the
        # --parent-session-pid option is tested and the underlying
        # Python subprocess can associate with this one's debug session
        # even though it is not a direct child process.
        if sys.platform == "win32":
            argv = ["cmd.exe", "/c"]
        else:
            argv = ["/bin/sh", "-c"]

        host, port = debugpy_cli.options.address
        access_token = debugpy_cli.options.adapter_access_token

        shell_args = [
            sys.executable,
            "-m",
            "debugpy",
            "--connect", f"{host}:{port}",
            "--parent-session-pid", str(os.getpid()),
            "--adapter-access-token", access_token,
            sys.argv[1],
        ]
        argv.append(" ".join(shell_args))

        subprocess.check_call(argv, env=dict(os.environ, DEBUGPY_RUNNING="false"))

    with debug.Session() as parent_session:
        with run(parent_session, target(parent, args=[child])):
            parent_session.set_breakpoints(child, all)

        with parent_session.wait_for_next_subprocess() as child_session:
            with child_session.start():
                child_session.set_breakpoints(child, all)

            child_session.wait_for_stop(
                "breakpoint",
                expected_frames=[some.dap.frame(child, line="bp")],
            )
            child_session.request_continue()


@pytest.mark.parametrize(
    "version, expected_connections",
    [((2, 7), 0), ((3, 9), 0), ((3, 10), 1)],
)
def test_subprocess_bootstrap_version_boundary(
    monkeypatch, tmp_path, version, expected_connections
):
    """Inherited bootstrap leaves unsupported children undebugged (gh-1193)."""
    import debugpy.server
    from debugpy.server import api as debugpy_api

    bootstrap_path = os.path.join(
        os.path.dirname(debugpy.server.__file__),
        "_subprocess_bootstrap",
        "sitecustomize.py",
    )
    with open(bootstrap_path) as f:
        code = compile(f.read(), bootstrap_path, "exec")

    connects = []
    monkeypatch.setattr(
        debugpy_api,
        "_configure_and_connect_subprocess",
        lambda *args, **kwargs: connects.append(args),
        raising=False,
    )
    (tmp_path / "sitecustomize.py").write_text("", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv("DEBUGPY_SUBPROCESS_NOTIFY", "127.0.0.1:65000")
    monkeypatch.delenv("DEBUGPY_SUBPROCESS_TOKEN", raising=False)

    with monkeypatch.context() as patch:
        patch.setattr(sys, "version_info", (*version, 0, "final", 0))
        exec(code, {"__name__": "sitecustomize", "__file__": bootstrap_path})
    assert len(connects) == expected_connections
