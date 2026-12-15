# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import builtins
import importlib.machinery
import io
import json
import os
import pickle
import py_compile
import pytest
import socket
import subprocess
import sys
import threading
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, Mock, call
import zipfile

import debugpy
from debugpy import common
from debugpy.common import log, messaging
from debugpy.server import cli as cli_module
from tests.patterns import some


_CAPTURE_MODULE = "_debugpy_cli_test_capture"


@pytest.fixture(autouse=True)
def isolate_startup_reservation(monkeypatch):
    monkeypatch.setattr(cli_module.api, "_startup_owner", None)
    monkeypatch.setattr(cli_module.api, "_startup_starting", False)
    monkeypatch.setattr(cli_module.api, "_startup_adapter", None)


_LAZY_IMPORT_MODES = [
    "normal",
    pytest.param(
        "all",
        marks=pytest.mark.skipif(
            not hasattr(sys, "set_lazy_imports"),
            reason="PEP 810 lazy imports require Python 3.15+",
        ),
    ),
]


def _install_capture_module(monkeypatch):
    capture = ModuleType(_CAPTURE_MODULE)
    monkeypatch.setitem(sys.modules, _CAPTURE_MODULE, capture)
    return capture


@pytest.mark.parametrize("lazy_mode", _LAZY_IMPORT_MODES)
@pytest.mark.parametrize("entrypoint", ["directory", "script"])
def test_cli_bootstrap_without_site_packages(tmp_path, lazy_mode, entrypoint):
    package_dir = os.path.dirname(os.path.abspath(debugpy.__file__))
    target = (
        package_dir
        if entrypoint == "directory"
        else os.path.join(package_dir, "__main__.py")
    )
    command = [sys.executable, "-B", "-E", "-S", "-Xfrozen_modules=off"]
    if hasattr(sys, "set_lazy_imports"):
        command += ["-X", f"lazy_imports={lazy_mode}"]
    result = subprocess.run(
        [*command, target, "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "Usage: debugpy" in result.stderr


@pytest.mark.parametrize("lazy_mode", _LAZY_IMPORT_MODES)
def test_eager_package_import_preserves_lazy_server(tmp_path, lazy_mode):
    package_dir = os.path.dirname(os.path.abspath(debugpy.__file__))
    code = (
        "import sys\n"
        f"sys.path.insert(0, {os.path.dirname(package_dir)!r})\n"
        "package = __import__('debugpy')\n"
        "assert callable(package.listen)\n"
        "assert 'debugpy.server' not in sys.modules\n"
        "if hasattr(sys, 'get_lazy_imports'):\n"
        f"    assert sys.get_lazy_imports() == {lazy_mode!r}\n"
    )
    command = [sys.executable, "-B", "-E", "-S", "-Xfrozen_modules=off"]
    if hasattr(sys, "set_lazy_imports"):
        command += ["-X", f"lazy_imports={lazy_mode}"]
    result = subprocess.run(
        [*command, "-c", code],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("lazy_mode", _LAZY_IMPORT_MODES)
@pytest.mark.parametrize("entry", ["cli", "in_process"])
def test_exit_shutdown_atexit_order(tmp_path, lazy_mode, entry):
    package_dir = os.path.dirname(os.path.abspath(debugpy.__file__))
    if entry == "cli":
        body = (
            "from debugpy.server import cli\n"
            "cli.options = cli.Options()\n"
            "cli.options.target_kind = 'code'\n"
            "cli.parse_argv = lambda: None\n"
            "cli.api.ensure_logging = lambda: None\n"
            "cli.run_code = lambda: None\n"
            "cli.main()\n"
            "from debugpy.common import log\n"
            "from debugpy.server.adapters import _core\n"
            "expected = ['log', 'shutdown', 'report_exit']\n"
            "matched = [\n"
            "    'log' if fn is log._close_files\n"
            "    else 'shutdown' if fn is _core._shutdown_adapter_on_exit\n"
            "    else 'report_exit' if getattr(fn, '__name__', None) == 'report_exit'\n"
            "    else None\n"
            "    for fn in registered\n"
            "]\n"
        )
    else:
        body = (
            "from debugpy.server import api\n"
            "api._listen_in_process('127.0.0.1', 0)\n"
            "listener = api._in_process_listener\n"
            "assert listener is not None\n"
            "try:\n"
            "    from debugpy.common import log\n"
            "    from debugpy.server.adapters import _core\n"
            "    expected = ['log', 'shutdown', 'listener_close']\n"
            "    matched = [\n"
            "        'log' if fn is log._close_files\n"
            "        else 'shutdown' if fn is _core._shutdown_adapter_on_exit\n"
            "        else 'listener_close' if fn == listener.close\n"
            "        else None\n"
            "        for fn in registered\n"
            "    ]\n"
            "finally:\n"
            "    listener.close()\n"
        )
    code = (
        "import atexit, sys\n"
        f"sys.path.insert(0, {os.path.dirname(package_dir)!r})\n"
        "registered = []\n"
        "orig_register = atexit.register\n"
        "def record(func, *args, **kwargs):\n"
        "    registered.append(func)\n"
        "    return orig_register(func, *args, **kwargs)\n"
        "atexit.register = record\n"
        + body
        + "assert [name for name in matched if name is not None] == expected, (\n"
        "    matched, registered\n"
        ")\n"
    )
    command = [sys.executable, "-B", "-E", "-S", "-Xfrozen_modules=off"]
    if hasattr(sys, "set_lazy_imports"):
        command += ["-X", f"lazy_imports={lazy_mode}"]
    result = subprocess.run(
        [*command, "-c", code],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


@pytest.fixture
def cli_exit_reporter(monkeypatch):
    options = cli_module.Options()
    options.target_kind = "code"
    monkeypatch.setattr(cli_module, "options", options)
    monkeypatch.setattr(cli_module, "parse_argv", lambda: None)
    monkeypatch.setattr(cli_module.api, "ensure_logging", lambda: None)
    adapter = SimpleNamespace(
        _has_started=True, channel=MagicMock(), _disable_output_redirection=Mock()
    )
    monkeypatch.setattr(cli_module.Adapter, "instance", adapter)
    callbacks = []
    monkeypatch.setattr(cli_module.atexit, "register", callbacks.append)
    return callbacks, adapter


@pytest.mark.parametrize(
    ("error", "exit_code"),
    [
        pytest.param(None, 0, id="normal"),
        pytest.param(SystemExit(), 0, id="exit-none"),
        pytest.param(SystemExit(True), 1, id="exit-bool"),
        pytest.param(SystemExit(23), 23, id="exit-code"),
        pytest.param(SystemExit("message"), 1, id="exit-message"),
        pytest.param(RuntimeError("failure"), 1, id="uncaught"),
        pytest.param(KeyboardInterrupt(), None, id="interrupt"),
        pytest.param(SystemExit(2**100), None, id="exit-overflow"),
    ],
)
def test_cli_reports_exit_during_finalization(
    monkeypatch, cli_exit_reporter, error, exit_code
):
    callbacks, adapter = cli_exit_reporter

    def run():
        if error is not None:
            raise error

    monkeypatch.setattr(cli_module, "run_code", run)
    if error is None:
        cli_module.main()
    else:
        with pytest.raises(type(error)) as raised:
            cli_module.main()
        assert raised.value is error

    adapter.channel.send_event.assert_not_called()
    assert len(callbacks) == 1
    callbacks[0]()
    if exit_code is None:
        adapter.channel.send_event.assert_not_called()
        adapter._disable_output_redirection.assert_not_called()
        adapter.channel.close.assert_not_called()
    else:
        adapter.channel.send_event.assert_called_once_with(
            "exited", {"exitCode": exit_code}, close_write=True
        )
        adapter._disable_output_redirection.assert_called_once_with()
        assert adapter.channel.wait.call_args_list == [
            call(timeout=cli_module._EXIT_GRACE_TIMEOUT, wait_for_handlers=False),
            call(timeout=cli_module._EXIT_DISCONNECT_TIMEOUT),
        ]
        adapter.channel.close.assert_called_once_with()


@pytest.mark.parametrize("platform", ["win32", "linux"])
@pytest.mark.parametrize(
    ("code", "windows_code", "posix_code"),
    [
        (False, 0, 0),
        (True, 1, 1),
        (-1, -1, 255),
        (-1073741510, -1073741510, 58),
        (-(1 << 31), -(1 << 31), 0),
        (0, 0, 0),
        (23, 23, 23),
        (256, 256, 0),
        ((1 << 31) - 1, (1 << 31) - 1, 255),
    ],
)
def test_system_exit_code(monkeypatch, platform, code, windows_code, posix_code):
    monkeypatch.setattr(cli_module.sys, "platform", platform)
    result = cli_module._system_exit_code(code)
    assert type(result) is int
    assert result == (windows_code if platform == "win32" else posix_code)


@pytest.mark.parametrize("started", [False, None])
def test_cli_exit_without_active_session(monkeypatch, cli_exit_reporter, started):
    callbacks, adapter = cli_exit_reporter
    monkeypatch.setattr(cli_module, "run_code", lambda: None)
    cli_module.main()
    if started is None:
        monkeypatch.setattr(cli_module.Adapter, "instance", None)
    else:
        adapter._has_started = started
    callbacks[0]()
    adapter.channel.send_event.assert_not_called()


def test_cli_pid_does_not_report_injector_exit(monkeypatch, cli_exit_reporter):
    callbacks, adapter = cli_exit_reporter
    cli_module.options.target_kind = "pid"
    monkeypatch.setattr(cli_module, "attach_to_pid", lambda: None)
    cli_module.main()
    assert callbacks == []
    adapter.channel.send_event.assert_not_called()


def test_cli_exit_reporting_closed_channel(monkeypatch, cli_exit_reporter):
    callbacks, adapter = cli_exit_reporter
    monkeypatch.setattr(cli_module, "run_code", lambda: None)
    monkeypatch.setattr(cli_module.log, "swallow_exception", Mock())
    adapter.channel.send_event.side_effect = messaging.NoMoreMessages(
        stream=SimpleNamespace(name="adapter")
    )
    cli_module.main()
    callbacks[0]()
    cli_module.log.swallow_exception.assert_called_once()
    adapter.channel.close.assert_called_once_with()


@pytest.mark.parametrize("exit_code", [0, 23])
def test_cli_exit_reporting_drain_timeout(monkeypatch, cli_exit_reporter, exit_code):
    callbacks, adapter = cli_exit_reporter

    def run():
        raise SystemExit(exit_code)

    monkeypatch.setattr(cli_module, "run_code", run)
    with pytest.raises(SystemExit):
        cli_module.main()
    events = []

    def record_close():
        events.append("close")

    def record_wait(*args, **kwargs):
        events.append(("wait", kwargs))
        if len(events) == 1:
            raise TimeoutError("peer has not closed")

    adapter.channel.close.side_effect = record_close
    adapter.channel.wait.side_effect = record_wait
    info = Mock()
    monkeypatch.setattr(cli_module.log, "info", info)

    callbacks[0]()

    adapter.channel.send_event.assert_called_once_with(
        "exited", {"exitCode": exit_code}, close_write=True
    )
    assert events == [
        (
            "wait",
            {"timeout": cli_module._EXIT_GRACE_TIMEOUT, "wait_for_handlers": False},
        ),
        "close",
        ("wait", {"timeout": cli_module._EXIT_DISCONNECT_TIMEOUT}),
    ]
    info.assert_called_once_with("Timed out draining debuggee exit channel; closing.")
    adapter.channel.close.assert_called_once_with()


def test_cli_exit_reporting_disconnect_timeout(monkeypatch, cli_exit_reporter):
    callbacks, adapter = cli_exit_reporter
    monkeypatch.setattr(cli_module, "run_code", lambda: None)
    cli_module.main()
    adapter.channel.wait.side_effect = [None, TimeoutError("disconnect stalled")]
    info = Mock()
    monkeypatch.setattr(cli_module.log, "info", info)

    callbacks[0]()

    assert adapter.channel.wait.call_args_list == [
        call(timeout=cli_module._EXIT_GRACE_TIMEOUT, wait_for_handlers=False),
        call(timeout=cli_module._EXIT_DISCONNECT_TIMEOUT),
    ]
    info.assert_called_once_with("Timed out waiting for debuggee disconnect cleanup.")
    adapter.channel.close.assert_called_once_with()


def test_cli_exit_reporting_close_error_skips_disconnect_wait(
    monkeypatch, cli_exit_reporter
):
    callbacks, adapter = cli_exit_reporter
    monkeypatch.setattr(cli_module, "run_code", lambda: None)
    cli_module.main()
    adapter.channel.wait.side_effect = TimeoutError("peer has not closed")
    adapter.channel.close.side_effect = OSError("bad descriptor")
    info = Mock()
    swallow = Mock()
    monkeypatch.setattr(cli_module.log, "info", info)
    monkeypatch.setattr(cli_module.log, "swallow_exception", swallow)

    callbacks[0]()

    adapter.channel.wait.assert_called_once_with(
        timeout=cli_module._EXIT_GRACE_TIMEOUT, wait_for_handlers=False
    )
    adapter.channel.close.assert_called_once_with()
    info.assert_called_once_with("Timed out draining debuggee exit channel; closing.")
    swallow.assert_called_once_with(
        "Could not close debuggee exit channel", level="info"
    )


def test_cli_exit_reporting_without_channel(monkeypatch, cli_exit_reporter):
    callbacks, adapter = cli_exit_reporter
    monkeypatch.setattr(cli_module, "run_code", lambda: None)
    info = Mock()
    monkeypatch.setattr(cli_module.log, "info", info)
    cli_module.main()
    adapter.channel = None
    callbacks[0]()
    info.assert_any_call(
        "Could not report debuggee exit status: channel is unavailable."
    )
    adapter._disable_output_redirection.assert_not_called()


def test_cli_exit_reporting_ignores_inherited_parent_pid(
    monkeypatch, cli_exit_reporter
):
    callbacks, adapter = cli_exit_reporter
    monkeypatch.setattr(cli_module, "run_code", lambda: None)
    adapter._pid = os.getpid() + 1
    cli_module.main()
    callbacks[0]()
    adapter.channel.send_event.assert_not_called()
    adapter._disable_output_redirection.assert_not_called()
    adapter.channel.close.assert_not_called()


@pytest.mark.timeout(30)
@pytest.mark.parametrize("traffic", ["idle", "queued", "inflight"])
def test_cli_final_event_survives_process_teardown(pyfile, traffic):
    @pyfile
    def child():
        import atexit
        import json
        import socket
        import sys
        import threading

        import debugpy
        from debugpy.common import messaging
        from debugpy.server import cli
        from debugpy.server.adapters._core import Adapter

        dap_port, control_port = map(int, sys.argv[1:3])
        traffic = sys.argv[3]
        print(json.dumps({"debugpy_file": debugpy.__file__}), flush=True)
        sock = socket.create_connection(("127.0.0.1", dap_port), timeout=5)
        control = socket.create_connection(("127.0.0.1", control_port), timeout=5)
        ready = threading.Event()
        read_gate = threading.Event()
        responding = threading.Event()
        response_gate = threading.Event()
        adapter = Adapter.__new__(Adapter)
        adapter._has_started = True
        adapter._output_redirection_active = False
        adapter._original_stdout = None
        adapter._original_stderr = None

        class Handlers:
            def ready_event(self, event):
                ready.set()

            def probe_request(self, request):
                if traffic != "inflight":
                    raise AssertionError("Queued request ran during finalization")
                responding.set()
                assert response_gate.wait(5)
                request.respond({})

            def disconnect(self):
                adapter._disable_output_redirection()

        stream = messaging.JsonIOStream.from_socket(sock)
        channel = adapter.channel = messaging.JsonMessageChannel(stream, Handlers())
        if traffic == "queued":
            parse = channel._parse_incoming_message

            def pause_after_ready():
                parse()
                assert read_gate.wait(5)

            channel._parse_incoming_message = pause_after_ready

        write_json = stream.write_json

        def coordinate_exit(value, encoder=None):
            write_json(value, encoder)
            if value.get("event") != "exited":
                return
            control.sendall(b"F")
            assert control.recv(1) == b"C"
            if traffic == "queued":
                sock.settimeout(5)
                assert sock.recv(1, socket.MSG_PEEK)
                sock.settimeout(None)
                read_gate.set()
            response_gate.set()

        stream.write_json = coordinate_exit
        Adapter.instance = adapter
        Adapter.connected_event.set()
        adapter._enable_output_redirection()
        captured_stdout = sys.stdout
        atexit.register(lambda: print("restored cleanup", flush=True))
        atexit.register(lambda: captured_stdout.write("captured cleanup\n"))
        channel.start()
        control.sendall(b"R")
        assert ready.wait(5)
        if traffic == "inflight":
            assert responding.wait(5)

        cli.options = cli.Options()
        setattr(cli.options, "target_kind", "code")
        cli.parse_argv = lambda: None
        cli.api.ensure_logging = lambda: None

        def run():
            sys.stdout.write("before exit\n")
            raise SystemExit(23)

        cli.run_code = run
        cli.main()

    with socket.socket() as listener, socket.socket() as control_listener:
        for sock in (listener, control_listener):
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            sock.settimeout(5)
        command = [
            sys.executable,
            "-Xfrozen_modules=off",
            str(child),
            str(listener.getsockname()[1]),
            str(control_listener.getsockname()[1]),
            traffic,
        ]
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as process:
            try:
                with (
                    listener.accept()[0] as sock,
                    control_listener.accept()[0] as control,
                ):
                    control.settimeout(5)
                    peer = messaging.JsonIOStream.from_socket(sock)
                    sock.settimeout(5)
                    try:
                        assert control.recv(1) == b"R"
                        peer.write_json({"seq": 1, "type": "event", "event": "ready"})
                        request = {"seq": 2, "type": "request", "command": "probe"}
                        if traffic == "inflight":
                            peer.write_json(request)
                        assert control.recv(1) == b"F"
                        if traffic == "queued":
                            peer.write_json(request)
                        control.sendall(b"C")

                        stdout, stderr = process.communicate(timeout=5)
                        assert process.returncode == 23, stderr.decode(errors="replace")
                        assert stderr == b""

                        output = peer.read_json()
                        exited = peer.read_json()
                        assert output == {
                            "seq": 1,
                            "type": "event",
                            "event": "output",
                            "body": {"category": "stdout", "output": "before exit\n"},
                        }
                        assert exited == {
                            "seq": 2,
                            "type": "event",
                            "event": "exited",
                            "body": {"exitCode": 23},
                        }
                        with pytest.raises(messaging.NoMoreMessages) as eof:
                            peer.read_json()
                        assert eof.value.cause is None
                        lines = stdout.splitlines()
                        metadata = json.loads(lines[0])
                        assert os.path.normcase(
                            metadata["debugpy_file"]
                        ) == os.path.normcase(debugpy.__file__)
                        assert lines[1:] == [b"captured cleanup", b"restored cleanup"]
                    finally:
                        peer.close()
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate(timeout=5)


@pytest.mark.timeout(30)
@pytest.mark.parametrize("peer_closes", [True, False])
def test_cli_exit_waits_for_slow_disconnect_handler(pyfile, peer_closes):
    @pyfile
    def child():
        import json
        import socket
        import sys
        import time

        import debugpy
        from debugpy.common import messaging
        from debugpy.server import cli
        from debugpy.server.adapters._core import Adapter

        dap_port = int(sys.argv[1])
        print(json.dumps({"debugpy_file": debugpy.__file__}), flush=True)
        sock = socket.create_connection(("127.0.0.1", dap_port), timeout=5)
        adapter = Adapter.__new__(Adapter)
        adapter._has_started = True
        adapter._output_redirection_active = False
        adapter._original_stdout = None
        adapter._original_stderr = None

        class Handlers:
            def disconnect(self):
                # Exceed _EXIT_GRACE_TIMEOUT while staying well under disconnect budget.
                time.sleep(0.25)
                print("disconnect-completed", flush=True)

        stream = messaging.JsonIOStream.from_socket(sock)
        channel = adapter.channel = messaging.JsonMessageChannel(stream, Handlers())
        Adapter.instance = adapter
        channel.start()

        cli._EXIT_GRACE_TIMEOUT = 0.05
        cli.options = cli.Options()
        setattr(cli.options, "target_kind", "code")
        cli.parse_argv = lambda: None
        cli.api.ensure_logging = lambda: None

        def run():
            raise SystemExit(23)

        cli.run_code = run
        cli.main()

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        command = [
            sys.executable,
            "-Xfrozen_modules=off",
            str(child),
            str(listener.getsockname()[1]),
        ]
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ) as process:
            try:
                with listener.accept()[0] as sock:
                    peer = messaging.JsonIOStream.from_socket(sock)
                    sock.settimeout(5)
                    try:
                        if peer_closes:
                            exited = peer.read_json()
                            with pytest.raises(messaging.NoMoreMessages) as eof:
                                peer.read_json()
                            peer.close()
                            stdout, stderr = process.communicate(timeout=5)
                        else:
                            stdout, stderr = process.communicate(timeout=5)
                            exited = peer.read_json()
                            with pytest.raises(messaging.NoMoreMessages) as eof:
                                peer.read_json()

                        assert process.returncode == 23, stderr.decode(errors="replace")
                        assert stderr == b""
                        assert exited == {
                            "seq": 1,
                            "type": "event",
                            "event": "exited",
                            "body": {"exitCode": 23},
                        }
                        assert eof.value.cause is None
                        lines = stdout.splitlines()
                        metadata = json.loads(lines[0])
                        assert os.path.normcase(
                            metadata["debugpy_file"]
                        ) == os.path.normcase(debugpy.__file__)
                        assert lines[1:] == [b"disconnect-completed"]
                    finally:
                        peer.close()
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate(timeout=5)


def test_cli_exit_disconnect_timeout_stays_below_process_exit_timeout():
    if common.PROCESS_EXIT_TIMEOUT is not None:
        assert (
            cli_module._EXIT_GRACE_TIMEOUT + cli_module._EXIT_DISCONNECT_TIMEOUT
            < common.PROCESS_EXIT_TIMEOUT
        )
    assert cli_module._default_exit_disconnect_timeout(None) == 2.0
    assert cli_module._default_exit_disconnect_timeout(5.0) == 2.0
    assert cli_module._default_exit_disconnect_timeout(1.0) == 0.5
    assert cli_module._default_exit_disconnect_timeout(-1.0) == 0.0


@pytest.mark.timeout(30)
def test_cli_exit_bounds_wait_for_blocked_disconnect_handler(pyfile):
    @pyfile
    def child():
        import json
        import socket
        import sys
        import threading

        import debugpy
        from debugpy.common import messaging
        from debugpy.server import cli
        from debugpy.server.adapters._core import Adapter

        dap_port = int(sys.argv[1])
        print(json.dumps({"debugpy_file": debugpy.__file__}), flush=True)
        sock = socket.create_connection(("127.0.0.1", dap_port), timeout=5)
        adapter = Adapter.__new__(Adapter)
        adapter._has_started = True
        adapter._output_redirection_active = False
        adapter._original_stdout = None
        adapter._original_stderr = None

        class Handlers:
            def disconnect(self):
                threading.Event().wait()

        stream = messaging.JsonIOStream.from_socket(sock)
        channel = adapter.channel = messaging.JsonMessageChannel(stream, Handlers())
        Adapter.instance = adapter
        channel.start()

        cli.options = cli.Options()
        setattr(cli.options, "target_kind", "code")
        cli.parse_argv = lambda: None
        cli.api.ensure_logging = lambda: None

        def run():
            raise SystemExit(23)

        cli.run_code = run
        cli.main()

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        command = [
            sys.executable,
            "-Xfrozen_modules=off",
            str(child),
            str(listener.getsockname()[1]),
        ]
        env = dict(os.environ)
        env["DEBUGPY_PROCESS_EXIT_TIMEOUT"] = "0.6"
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env
        ) as process:
            try:
                with listener.accept()[0] as sock:
                    peer = messaging.JsonIOStream.from_socket(sock)
                    sock.settimeout(5)
                    try:
                        exited = peer.read_json()
                        with pytest.raises(messaging.NoMoreMessages) as eof:
                            peer.read_json()
                        peer.close()
                        stdout, stderr = process.communicate(timeout=2.5)

                        assert process.returncode == 23, stderr.decode(errors="replace")
                        assert stderr == b""
                        assert exited == {
                            "seq": 1,
                            "type": "event",
                            "event": "exited",
                            "body": {"exitCode": 23},
                        }
                        assert eof.value.cause is None
                        lines = stdout.splitlines()
                        metadata = json.loads(lines[0])
                        assert os.path.normcase(
                            metadata["debugpy_file"]
                        ) == os.path.normcase(debugpy.__file__)
                    finally:
                        peer.close()
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate(timeout=5)


def test_run_file_as_main_sets_script_globals(tmpdir, monkeypatch):
    capture = _install_capture_module(monkeypatch)
    previous_mp_main = ModuleType("previous_mp_main")
    monkeypatch.setitem(sys.modules, "__mp_main__", previous_mp_main)
    script = tmpdir.join("script.py")
    script.write(
        "import sys\n"
        f"import {_CAPTURE_MODULE} as capture\n"
        "capture.values = {\n"
        "    '__name__': __name__,\n"
        "    '__file__': __file__,\n"
        "    '__cached__': globals().get('__cached__'),\n"
        "    'cached_present': '__cached__' in globals(),\n"
        "    '__doc__': __doc__,\n"
        "    '__loader__': __loader__,\n"
        "    '__package__': __package__,\n"
        "    '__spec__': __spec__,\n"
        "    'aliases_match': (\n"
        "        sys.modules['__main__'] is sys.modules['__mp_main__']\n"
        "    ),\n"
        "    'co_filename': (lambda: None).__code__.co_filename,\n"
        "}\n"
    )

    cli_module._run_file_as_main(script.strpath)

    assert capture.values == {
        "__name__": "__main__",
        "__file__": script.strpath,
        "__cached__": None,
        "cached_present": sys.version_info < (3, 15),
        "__doc__": None,
        "__loader__": None,
        "__package__": "",
        "__spec__": None,
        "aliases_match": True,
        "co_filename": script.strpath,
    }
    assert sys.modules["__mp_main__"] is previous_mp_main


def test_run_file_as_main_does_not_create_mp_main_alias(tmpdir, monkeypatch):
    capture = _install_capture_module(monkeypatch)
    monkeypatch.delitem(sys.modules, "__mp_main__", raising=False)
    script = tmpdir.join("script.py")
    script.write(
        "import sys\n"
        f"import {_CAPTURE_MODULE} as capture\n"
        "capture.mp_main_present = '__mp_main__' in sys.modules\n"
    )

    cli_module._run_file_as_main(script.strpath)

    assert not capture.mp_main_present
    assert "__mp_main__" not in sys.modules


def test_run_file_as_main_preserves_mp_main_created_by_script(
    tmpdir, monkeypatch
):
    capture = _install_capture_module(monkeypatch)
    monkeypatch.delitem(sys.modules, "__mp_main__", raising=False)
    script = tmpdir.join("script.py")
    script.write(
        "import sys\n"
        "from types import ModuleType\n"
        f"import {_CAPTURE_MODULE} as capture\n"
        "capture.mp_main = ModuleType('created_mp_main')\n"
        "sys.modules['__mp_main__'] = capture.mp_main\n"
    )

    cli_module._run_file_as_main(script.strpath)

    assert sys.modules["__mp_main__"] is capture.mp_main


def test_run_file_as_main_executes_pyc(tmpdir, monkeypatch):
    capture = _install_capture_module(monkeypatch)
    source = tmpdir.join("compiled_source.py")
    bytecode = tmpdir.join("compiled.pyc")
    source.write(
        f"import {_CAPTURE_MODULE} as capture\n"
        "capture.value = 'compiled bytecode'\n"
    )
    py_compile.compile(source.strpath, cfile=bytecode.strpath, doraise=True)

    cli_module._run_file_as_main(bytecode.strpath)

    assert capture.value == "compiled bytecode"


def test_run_file_as_main_honors_source_encoding(tmpdir, monkeypatch):
    capture = _install_capture_module(monkeypatch)
    script = tmpdir.join("encoded.py")
    source = (
        "# coding: latin-1\n"
        f"import {_CAPTURE_MODULE} as capture\n"
        "capture.value = 'caf\xe9'\n"
    )
    with open(script.strpath, "wb") as stream:
        stream.write(source.encode("latin-1"))

    cli_module._run_file_as_main(script.strpath)

    assert capture.value == "caf\xe9"


def test_run_file_as_main_restores_process_state_after_exception(
    tmpdir, monkeypatch
):
    script = tmpdir.join("raises.py")
    script.write(
        "import sys\n"
        "from types import ModuleType\n"
        "sys.modules['__main__'] = ModuleType('replacement_main')\n"
        "sys.modules['__mp_main__'] = ModuleType('replacement_mp_main')\n"
        "sys.argv[0] = 'replacement_argv0'\n"
        "raise RuntimeError('expected failure')\n"
    )
    previous_main = sys.modules["__main__"]
    previous_mp_main = ModuleType("previous_mp_main")
    previous_argv = list(sys.argv)
    monkeypatch.setitem(sys.modules, "__mp_main__", previous_mp_main)

    with pytest.raises(RuntimeError, match="expected failure"):
        cli_module._run_file_as_main(script.strpath)

    assert sys.modules["__main__"] is previous_main
    assert sys.modules["__mp_main__"] is previous_mp_main
    assert sys.argv == previous_argv


@pytest.mark.parametrize("runpy_state", ["legacy_signature", "missing"])
def test_run_file_as_main_ignores_private_runpy_loader(
    tmpdir, monkeypatch, runpy_state
):
    capture = _install_capture_module(monkeypatch)
    script = tmpdir.join("script.py")
    script.write(
        f"import {_CAPTURE_MODULE} as capture\n"
        "capture.values = (__name__, __file__)\n"
    )
    bytecode = tmpdir.join("compiled.pyc")
    py_compile.compile(script.strpath, cfile=bytecode.strpath, doraise=True)

    if runpy_state == "legacy_signature":
        # Simulate CPython 3.12.0-3.12.5's (run_name, fname) signature.
        def _legacy_get_code_from_file(run_name, fname):
            raise AssertionError("private runpy._get_code_from_file must not be called")

        monkeypatch.setattr(
            cli_module.runpy, "_get_code_from_file", _legacy_get_code_from_file
        )
    else:
        monkeypatch.delattr(cli_module.runpy, "_get_code_from_file", raising=False)

    cli_module._run_file_as_main(script.strpath)
    assert capture.values == ("__main__", script.strpath)

    capture.values = None
    cli_module._run_file_as_main(bytecode.strpath)
    assert capture.values == ("__main__", bytecode.strpath)


def test_get_code_from_file_passes_compile_flags_and_module(tmpdir, monkeypatch):
    script = tmpdir.join("script.py")
    script.write("value = 1\n")
    real_compile = builtins.compile
    real_supports_module = cli_module._COMPILE_SUPPORTS_MODULE
    calls = []

    def spy_compile(*args, **kwargs):
        calls.append(dict(kwargs))
        return real_compile(*args, **kwargs)

    monkeypatch.setattr(builtins, "compile", spy_compile)
    code = cli_module._get_code_from_file(script.strpath, "__main__")
    assert code.co_filename == script.strpath
    expected_kwargs = {"dont_inherit": True}
    if sys.version_info >= (3, 15):
        expected_kwargs["module"] = "__main__"
    assert calls == [expected_kwargs]

    # Exercise the toggled capability branch without depending on interpreter version.
    calls.clear()
    toggled = not real_supports_module
    monkeypatch.setattr(cli_module, "_COMPILE_SUPPORTS_MODULE", toggled)

    def compat_compile(*args, **kwargs):
        calls.append(dict(kwargs))
        if not real_supports_module:
            kwargs.pop("module", None)
        return real_compile(*args, **kwargs)

    monkeypatch.setattr(builtins, "compile", compat_compile)
    cli_module._get_code_from_file(script.strpath, "__main__")
    toggled_expected = {"dont_inherit": True}
    if toggled:
        toggled_expected["module"] = "__main__"
    assert calls == [toggled_expected]


def test_run_file_as_main_accepts_pathlike(tmp_path, monkeypatch):
    capture = _install_capture_module(monkeypatch)
    script = tmp_path / "script.py"
    script.write_text(
        "import sys\n"
        f"import {_CAPTURE_MODULE} as capture\n"
        "capture.values = {\n"
        "    '__file__': __file__,\n"
        "    'argv0': sys.argv[0],\n"
        "    'co_filename': (lambda: None).__code__.co_filename,\n"
        "}\n",
        encoding="utf-8",
    )

    cli_module._run_file_as_main(script)

    assert capture.values == {
        "__file__": str(script),
        "argv0": str(script),
        "co_filename": str(script),
    }


def test_run_importer_path_as_main_uses_custom_importer(tmpdir, monkeypatch):
    capture = _install_capture_module(monkeypatch)
    target = tmpdir.join("custom-target")
    target.write("")
    origin = "custom://__main__.py"
    source = (
        "import sys\n"
        f"import {_CAPTURE_MODULE} as capture\n"
        "capture.values = {\n"
        "    '__file__': __file__,\n"
        "    '__spec_origin__': __spec__.origin,\n"
        "    'aliases_match': (\n"
        "        sys.modules['__main__'] is sys.modules['__mp_main__']\n"
        "    ),\n"
        "    'argv0': sys.argv[0],\n"
        "}\n"
    )
    code = compile(source, origin, "exec")

    class Importer:
        def find_spec(self, fullname, target=None):
            if fullname == "__main__":
                return importlib.machinery.ModuleSpec(
                    fullname, self, origin=origin
                )
            return None

        def get_code(self, fullname):
            assert fullname == "__main__"
            return code

    importer = Importer()

    def path_hook(path):
        if path == target.strpath:
            return importer
        raise ImportError

    monkeypatch.setattr(sys, "path_hooks", [path_hook, *sys.path_hooks])
    monkeypatch.delitem(sys.path_importer_cache, target.strpath, raising=False)
    previous_mp_main = ModuleType("previous_mp_main")
    monkeypatch.setitem(sys.modules, "__mp_main__", previous_mp_main)
    previous_path = list(sys.path)

    try:
        assert cli_module.get_importer(target.strpath) is importer
        cli_module._run_importer_path_as_main(target.strpath)
    finally:
        sys.path_importer_cache.pop(target.strpath, None)

    assert capture.values == {
        "__file__": origin,
        "__spec_origin__": origin,
        "aliases_match": True,
        "argv0": target.strpath,
    }
    assert sys.modules["__mp_main__"] is previous_mp_main
    assert sys.path == previous_path


def test_run_importer_path_as_main_restores_state_after_exception(
    tmpdir, monkeypatch
):
    directory = tmpdir.mkdir("application")
    directory.join("__main__.py").write(
        "import os\n"
        "import sys\n"
        "sys.modules['__main__'] = None\n"
        "sys.modules['__mp_main__'] = None\n"
        "sys.argv[0] = 'replacement_argv0'\n"
        "sys.path.remove(os.path.dirname(__file__))\n"
        "raise RuntimeError('expected failure')\n"
    )
    previous_main = sys.modules["__main__"]
    previous_mp_main = ModuleType("previous_mp_main")
    previous_argv = list(sys.argv)
    previous_path = list(sys.path)
    monkeypatch.setitem(sys.modules, "__mp_main__", previous_mp_main)

    assert cli_module.get_importer(directory.strpath) is not None
    with pytest.raises(RuntimeError, match="expected failure"):
        cli_module._run_importer_path_as_main(directory.strpath)

    assert sys.modules["__main__"] is previous_main
    assert sys.modules["__mp_main__"] is previous_mp_main
    assert sys.argv == previous_argv
    assert sys.path == previous_path


def test_run_file_preserves_custom_importer_routing(tmpdir, monkeypatch):
    target = tmpdir.join("custom-target")
    target.write("")
    importer = object()
    calls = []

    monkeypatch.setattr(cli_module.options, "target", target.strpath)
    monkeypatch.setattr(cli_module, "start_debugging", lambda target: None)
    monkeypatch.setattr(
        cli_module, "_describe_environment_without_tracing", lambda header: None
    )
    monkeypatch.setattr(cli_module, "_ensure_settrace_on_main_thread", lambda: None)
    monkeypatch.setattr(cli_module, "get_importer", lambda path: importer)
    monkeypatch.setattr(
        cli_module,
        "_run_importer_path_as_main",
        lambda path: calls.append(path),
    )
    monkeypatch.setattr(
        cli_module,
        "_run_file_as_main",
        lambda path: pytest.fail("custom importer target ran as a plain file"),
    )
    monkeypatch.setattr(sys, "path", list(sys.path))

    cli_module.run_file()

    assert calls == [target.strpath]


@pytest.mark.parametrize(
    "target_kind", ["file", "module", "code", "directory", "archive"]
)
@pytest.mark.parametrize(
    ("python_args", "safe_path_env", "explicit_path", "skip_prepend"),
    [
        pytest.param([], None, False, False, id="normal"),
        pytest.param(["-I"], None, False, True, id="isolated"),
        pytest.param(
            ["-P"],
            None,
            False,
            True,
            id="safe-path",
            marks=pytest.mark.skipif(
                sys.version_info < (3, 11), reason="-P requires Python 3.11+"
            ),
        ),
        pytest.param(
            [],
            "1",
            False,
            hasattr(sys.flags, "safe_path"),
            id="safe-path-env",
        ),
        pytest.param(
            [],
            "0",
            False,
            hasattr(sys.flags, "safe_path"),
            id="safe-path-env-zero",
        ),
        pytest.param(["-E"], "1", False, False, id="ignored-env"),
        pytest.param(
            ["-P"],
            None,
            True,
            True,
            id="explicit-path",
            marks=pytest.mark.skipif(
                sys.version_info < (3, 11), reason="-P requires Python 3.11+"
            ),
        ),
    ],
)
def test_cli_import_path_policy(
    tmpdir, target_kind, python_args, safe_path_env, explicit_path, skip_prepend
):
    cwd = tmpdir.mkdir("cwd")
    target_parent = tmpdir.mkdir("targets")
    application = target_parent.mkdir("application")
    helper = "_debugpy_cli_path_helper"
    outside = "_debugpy_cli_path_outside"
    application.join(helper + ".py").write("")
    cwd.join(helper + ".py").write("")
    target_parent.join(outside + ".py").write("")
    source = (
        "import importlib.util\n"
        "import json\n"
        "import sys\n"
        f"helper = importlib.util.find_spec({helper!r})\n"
        "if helper is not None:\n"
        f"    import {helper}\n"
        "print(json.dumps({\n"
        "    'path': sys.path,\n"
        "    'helper': helper is not None,\n"
        f"    'outside': importlib.util.find_spec({outside!r}) is not None,\n"
        "}))\n"
    )
    import_dir = application
    if target_kind == "file":
        target = application.join("script.py")
        target.write(source)
        target = target.strpath
    elif target_kind == "module":
        package = cwd.mkdir("_debugpy_cli_path_package")
        package.join("__init__.py").write("print('PARENT_IMPORTED', flush=True)\n")
        package.join("child.py").write(source)
        target = "_debugpy_cli_path_package.child"
        import_dir = cwd
    elif target_kind == "code":
        target = source
        import_dir = cwd
    elif target_kind == "directory":
        application.join("__main__.py").write(source)
        target = application.strpath
    else:
        archive_path = target_parent.join("application.pyz")
        with zipfile.ZipFile(archive_path.strpath, "w") as archive:
            archive.writestr("__main__.py", source)
            archive.writestr(helper + ".py", "")
        target = archive_path.strpath
        import_dir = target_parent

    bootstrap = tmpdir.join("bootstrap.py")
    bootstrap.write(
        "import json\n"
        "import sys\n"
        "from debugpy.server import cli\n"
        "cli.start_debugging = lambda target: print('START_DEBUGGING', flush=True)\n"
        "cli._describe_environment_without_tracing = lambda header: None\n"
        "cli._ensure_settrace_on_main_thread = lambda: None\n"
        + ("sys.path.append('')\n" if explicit_path else "")
        + "print(json.dumps(sys.path), flush=True)\n"
        "cli.options.target = sys.argv[2]\n"
        "getattr(cli, 'run_' + sys.argv[1])()\n"
    )
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONSAFEPATH", None)
    if safe_path_env is not None:
        env["PYTHONSAFEPATH"] = safe_path_env
    if explicit_path:
        env["PYTHONPATH"] = import_dir.strpath
    run_kind = target_kind if target_kind in ("module", "code") else "file"
    result = subprocess.run(
        [
            sys.executable,
            "-Xfrozen_modules=off",
            *python_args,
            bootstrap.strpath,
            run_kind,
            target,
        ],
        cwd=cwd.strpath,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    lines = result.stdout.splitlines()
    if target_kind == "module" and skip_prepend and not explicit_path:
        assert result.returncode != 0
        assert "No module named '_debugpy_cli_path_package'" in result.stderr
        assert "PARENT_IMPORTED" not in lines
        return

    assert result.returncode == 0, result.stderr
    original_path = json.loads(lines[0])
    captured = json.loads(lines[-1])
    prefix = []
    if not skip_prepend:
        prefix.append("" if run_kind in ("module", "code") else import_dir.strpath)
    if target_kind == "directory":
        prefix = [target]
    elif target_kind == "archive":
        prefix.insert(0, target)
    assert captured["path"] == prefix + original_path
    assert captured["helper"] is (
        target_kind in ("directory", "archive") or not skip_prepend or explicit_path
    )
    assert captured["outside"] is (
        target_kind == "archive" and (not skip_prepend or explicit_path)
    )
    if target_kind == "module":
        assert lines.index("PARENT_IMPORTED") < lines.index("START_DEBUGGING")


@pytest.fixture
def cli(pyfile):
    @pyfile
    def cli_parser():
        import os
        import pickle
        import sys
        from debugpy.server import cli

        try:
            cli.parse_argv()
        except Exception as exc:
            os.write(1, pickle.dumps(exc))
            sys.exit(1)

        # Check that sys.argv has the correct type after parsing - there should be no bytes.
        assert all(isinstance(s, str) for s in sys.argv)

        # We only care about options that correspond to public switches.
        options = {
            name: getattr(cli.options, name)
            for name in [
                "address",
                "config",
                "log_to",
                "log_to_stderr",
                "mode",
                "target",
                "target_kind",
                "wait_for_client",
                "parent_session_pid",
                "linux_attach_prefer_lldb",
            ]
        }
        os.write(1, pickle.dumps([sys.argv[1:], options]))

    def parse(args, extra_argv=None):
        env = os.environ.copy()
        env.pop("DEBUGPY_EXTRA_ARGV", None)
        if extra_argv is not None:
            env["DEBUGPY_EXTRA_ARGV"] = extra_argv
        log.debug("Parsing argv: {0!r}", args)
        try:
            output = subprocess.check_output(
                [sys.executable, "-u", cli_parser.strpath] + args, env=env
            )
            argv, options = pickle.loads(output)
        except subprocess.CalledProcessError as exc:
            raise pickle.loads(exc.output)

        log.debug("Adjusted sys.argv: {0!r}", argv)
        log.debug("Parsed options: {0!r}", options)
        return argv, options

    return parse


def _expected_address(address):
    host, sep, port = address.rpartition(":")
    host = host.strip("[]")
    if sep:
        return (host, int(port))
    return ("127.0.0.1", int(address))


@pytest.mark.parametrize(
    "target_kind,target_arg,target",
    [
        pytest.param("file", ["spam.py"], "spam.py", id="file"),
        pytest.param("module", ["-m", "spam"], "spam", id="module"),
        pytest.param("code", ["-c", "123"], "123", id="code"),
    ],
)
@pytest.mark.parametrize("mode", ["listen", "connect"])
@pytest.mark.parametrize("address", ["8888", "localhost:8888", "[::1]:8888"])
@pytest.mark.parametrize("wait_for_client", [False, True])
def test_parses_targets_without_script_args(
    cli, target_kind, target_arg, target, mode, address, wait_for_client
):
    expected_options = {
        "mode": mode,
        "target_kind": target_kind,
        "wait_for_client": wait_for_client,
        "address": _expected_address(address),
        "target": target,
    }

    args = ["--" + mode, address]

    if wait_for_client:
        args += ["--wait-for-client"]

    args += target_arg

    argv, options = cli(args)
    assert argv == []
    assert options == some.dict.containing(expected_options)


@pytest.mark.parametrize(
    "target_kind,target_arg,target",
    [
        pytest.param("file", ["spam.py"], "spam.py", id="file"),
        pytest.param("module", ["-m", "spam"], "spam", id="module"),
        pytest.param("code", ["-c", "123"], "123", id="code"),
    ],
)
@pytest.mark.parametrize("mode", ["listen", "connect"])
@pytest.mark.parametrize("address", ["8888", "localhost:8888", "[::1]:8888"])
@pytest.mark.parametrize("wait_for_client", [False, True])
def test_parses_targets_with_script_args(
    cli, target_kind, target_arg, target, mode, address, wait_for_client
):
    script_args = [
        "ham",
        "--listen",
        "--wait-for-client",
        "-y",
        "spam",
        "--",
        "--connect",
        "-c",
        "--something",
        "-m",
    ]

    expected_options = {
        "mode": mode,
        "target_kind": target_kind,
        "wait_for_client": wait_for_client,
        "address": _expected_address(address),
        "target": target,
    }

    args = ["--" + mode, address]
    if wait_for_client:
        args += ["--wait-for-client"]
    args += target_arg
    args += script_args

    argv, options = cli(args)
    assert argv == script_args
    assert options == some.dict.containing(expected_options)


@pytest.mark.parametrize("value", [None, True, False])
def test_configure_subProcess(cli, value):
    args = ["--listen", "8888"]

    if value is not None:
        args += ["--configure-subProcess", str(value)]

    args += ["spam.py"]
    _, options = cli(args)

    if value is None:
        assert "subProcess" not in options["config"]
    else:
        assert options["config"]["subProcess"] is value


def test_configure_subprocess_rejects_invalid_boolean(cli):
    with pytest.raises(Exception):
        cli(["--listen", "8888", "--configure-subProcess", "1", "spam.py"])


@pytest.mark.parametrize("value", [True, False])
def test_configure_justMyCode(cli, value):
    # See https://github.com/microsoft/debugpy/issues/1886.
    args = ["--listen", "8888", "--configure-justMyCode", str(value), "spam.py"]
    _, options = cli(args)

    assert options["config"]["justMyCode"] == value


def test_configure_justMyCode_rejects_invalid_boolean(cli):
    with pytest.raises(Exception):
        cli(["--listen", "8888", "--configure-justMyCode", "1", "spam.py"])


@pytest.mark.parametrize(
    "name, value, expected",
    [
        ("redirectOutput", "true", True),
        ("redirectOutput", "False", False),
        ("maxExceptionStackFrames", "-2", -2),
        ("maxExceptionStackFrames", "0", 0),
        ("maxExceptionStackFrames", "3", 3),
        ("rules", "[]", []),
        (
            "rules",
            '[{"path":"C:\\\\a path\\\\**","include":false},'
            '{"module":"vendor.*","include":true}]',
            [
                {"path": "C:\\a path\\**", "include": False},
                {"module": "vendor.*", "include": True},
            ],
        ),
    ],
    ids=[
        "redirect-on", "redirect-off", "limit-negative", "limit-zero",
        "limit-positive", "rules-empty", "rules-path-and-module",
    ],
)
def test_configure_session_defaults(cli, name, value, expected):
    _, options = cli(
        ["--listen", "8888", "--configure-" + name, value, "spam.py"]
    )
    assert options["config"][name] == expected


@pytest.mark.parametrize(
    "name, value",
    [
        ("redirectOutput", "1"),
        ("maxExceptionStackFrames", "true"),
        ("maxExceptionStackFrames", "1.5"),
        ("rules", "not-json"),
        ("rules", "{}"),
        ("rules", '[{"module":"vendor","include":1}]'),
        ("rules", '[{"path":null,"include":false}]'),
        ("rules", '[{"include":false}]'),
    ],
    ids=[
        "redirect-non-bool", "limit-bool", "limit-float", "rules-not-json",
        "rules-not-array", "rule-non-bool-include", "rule-null-path",
        "rule-no-selector",
    ],
)
def test_configure_rejects_invalid_session_defaults(cli, name, value):
    with pytest.raises(ValueError, match=name):
        cli(["--listen", "8888", "--configure-" + name, value, "spam.py"])


@pytest.mark.parametrize(
    "name, value",
    [("qt", "pyqt5"), ("guiEventLoop", "qt4")],
)
def test_configure_rejects_unsupported_gui(cli, name, value):
    with pytest.raises(ValueError, match=f"'{name}' must be one of"):
        cli(["--listen", "8888", "--configure-" + name, value, "spam.py"])


def test_configure_accepts_gui_defaults(cli):
    _, options = cli(
        ["--listen", "8888", "--configure-qt", "auto", "--configure-guiEventLoop", "tk", "spam.py"]
    )
    assert options["config"]["qt"] == "auto"
    assert options["config"]["guiEventLoop"] == "tk"


@pytest.mark.parametrize("value", ["True", "False"])
def test_configure_rejects_gevent(cli, value):
    with pytest.raises(ValueError, match="Unknown property 'gevent'"):
        cli(["--listen", "8888", "--configure-gevent", value, "spam.py"])


def test_pid_attach_forwards_startup_config(monkeypatch):
    from debugpy.server import attach_to_pid

    config = {
        "redirectOutput": True,
        "maxExceptionStackFrames": -2,
        "rules": [],
        "qt": "auto",
        "guiEventLoop": "matplotlib",
    }
    options = cli_module.Options()
    options.target = 12345
    options.mode = "connect"
    options.address = ("127.0.0.1", 5678)
    options.config = config
    monkeypatch.setattr(cli_module, "options", options)
    attach = Mock()
    monkeypatch.setattr(attach_to_pid, "attach", attach)

    cli_module.attach_to_pid()

    attach.assert_called_once_with(
        pid=12345,
        mode="connect",
        address=("127.0.0.1", 5678),
        wait_for_client=options.wait_for_client,
        log_to=options.log_to,
        adapter_access_token=options.adapter_access_token,
        config=config,
        linux_attach_prefer_lldb=options.linux_attach_prefer_lldb,
    )


@pytest.mark.parametrize(
    "address",
    [
        pytest.param("", id="empty"),
        pytest.param("localhost", id="host-only"),
        pytest.param("localhost:", id="missing-port"),
        pytest.param("localhost:notaport", id="nonnumeric-port"),
        pytest.param("localhost:65536", id="port-too-large"),
        pytest.param("localhost:-1", id="negative-port"),
    ],
)
def test_rejects_malformed_addresses(cli, address):
    with pytest.raises(Exception):
        cli(["--listen", address, "spam.py"])


@pytest.mark.parametrize(
    "switch",
    [
        pytest.param("--xyz", id="unknown-long"),
        pytest.param("-z", id="unknown-short"),
        pytest.param("--LISTEN", id="wrong-case"),
    ],
)
def test_unsupported_switch(cli, switch):
    with pytest.raises(Exception):
        cli(["--listen", "8888", switch, "123", "spam.py"])


@pytest.mark.parametrize(
    "option",
    [
        pytest.param("--configure-xyz", id="unknown-option"),
        pytest.param("--configure-sub_process", id="wrong-name"),
    ],
)
def test_unsupported_configure(cli, option):
    with pytest.raises(Exception):
        cli(["--connect", "127.0.0.1:8888", option, "123", "spam.py"])


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(["spam.py"], id="file-target"),
        pytest.param(["-m", "spam"], id="module-target"),
        pytest.param(["-c", "123"], id="code-target"),
    ],
)
def test_mode_required(cli, args):
    with pytest.raises(Exception):
        cli(args)


@pytest.mark.parametrize("address", ["8888", "localhost:8888", "[::1]:8888"])
def test_parses_parent_session_pid(cli, address):
    _, options = cli(["--connect", address, "--parent-session-pid", "1234", "spam.py"])
    assert options["parent_session_pid"] == 1234


def test_parent_session_pid_defaults_to_none(cli):
    _, options = cli(["--connect", "8888", "spam.py"])
    assert options["parent_session_pid"] is None


def test_parent_session_pid_requires_connect(cli):
    with pytest.raises(Exception):
        cli(["--listen", "8888", "--parent-session-pid", "1234", "spam.py"])


@pytest.mark.parametrize(
    "target_kind,target_arg,target",
    [
        ("file", ["spam.py"], "spam.py"),
        ("module", ["-m", "spam"], "spam"),
        ("code", ["-c", "pass"], "pass"),
        ("pid", ["--pid", "1234"], 1234),
    ],
)
@pytest.mark.parametrize("mode", ["listen", "connect"])
def test_environment_connection_and_configuration(
    cli, target_kind, target_arg, target, mode
):
    script_args = ["arg", "--listen", "--configure-subProcess", "application-value"]
    argv, options = cli(
        target_arg + script_args,
        "--" + mode + " 5678 --configure-subProcess False",
    )

    assert argv == script_args
    assert options == some.dict.containing(
        {
            "mode": mode,
            "address": _expected_address("5678"),
            "config": {"subProcess": False},
            "target_kind": target_kind,
            "target": target,
        }
    )


@pytest.mark.parametrize(
    "extra_argv",
    [
        "--listen 5678 --configure-subProcess False --log-to env-logs "
        "--log-to-stderr --wait-for-client",
        "--listen invalid --configure-subProcess invalid",
        "--listen 1 --listen 2 --configure-subProcess False "
        "--configure-subProcess False --log-to-stderr --log-to-stderr",
        "--listen",
        "--configure-subProcess",
    ],
)
def test_command_line_overrides_environment_before_module_target(cli, extra_argv):
    script_args = ["arg", "--connect", "-m", "--configure-subProcess", "app-value"]
    argv, options = cli(
        [
            "--listen",
            "8888",
            "--configure-subProcess",
            "True",
            "--log-to",
            "cli-logs",
            "--log-to-stderr",
            "--wait-for-client",
            "-m",
            "spam",
        ]
        + script_args,
        "--configure-justMyCode False " + extra_argv,
    )

    assert argv == script_args
    assert options == some.dict.containing(
        {
            "address": _expected_address("8888"),
            "config": {"subProcess": True, "justMyCode": False},
            "log_to": "cli-logs",
            "log_to_stderr": True,
            "wait_for_client": True,
            "target_kind": "module",
            "target": "spam",
        }
    )


@pytest.mark.parametrize(
    "extra_argv", [None, "", " \t\r\n"], ids=["unset", "empty", "whitespace"]
)
@pytest.mark.parametrize(
    "target_arg,target_kind,target",
    [(["-c", ""], "code", ""), (["--pid", "0"], "pid", 0)],
)
def test_empty_environment_preserves_target_semantics(
    cli, extra_argv, target_arg, target_kind, target
):
    argv, options = cli(["--listen", "8888"] + target_arg + ["arg"], extra_argv)

    assert argv == ["arg"]
    assert options == some.dict.containing(
        {"target_kind": target_kind, "target": target, "config": {}}
    )


@pytest.mark.parametrize(
    "args,extra_argv,error",
    [
        (["spam.py"], "--listen", "--listen: missing <address>"),
        (["spam.py"], "--listen invalid", "invalid port number"),
        (["--listen", "8888"], "--pid", "--pid: missing <pid>"),
        ([], "--listen 5678", "missing target:"),
        (
            ["--listen", "8888", "spam.py"],
            "--xyz credential-canary",
            "unrecognized switch --xyz",
        ),
        (
            ["--listen", "8888", "spam.py"],
            "--unknown-debugpy-switch",
            "unrecognized switch --unknown-debugpy-switch",
        ),
        (
            [
                "--listen",
                "8888",
                "--linux-attach-prefer-lldb",
                "--linux-attach-prefer-lldb",
                "spam.py",
            ],
            None,
            "duplicate switch on command line: --linux-attach-prefer-lldb",
        ),
        (
            ["--listen", "8888", "spam.py"],
            "--linux-attach-prefer-lldb --linux-attach-prefer-lldb",
            "duplicate switch from environment: --linux-attach-prefer-lldb",
        ),
        (
            ["--listen", "8888", "spam.py"],
            "--configure-xyz credential-canary",
            "Unknown property 'xyz'",
        ),
        (
            ["--listen", "8888", "spam.py"],
            "--configure-subProcess invalid",
            "'subProcess' must be a bool",
        ),
        (
            ["--listen", "8888", "spam.py"],
            "--configure-subProcess",
            "--configure-subProcess: missing <value>",
        ),
        (
            ["--listen", "8888", "spam.py"],
            "--configure-subProcess True --configure-subProcess False",
            "duplicate switch from environment: --configure-subProcess",
        ),
        (
            ["spam.py"],
            "--listen 5678 --listen 5679",
            "duplicate switch from environment: --listen",
        ),
        (
            ["--listen", "8888", "--listen", "9999", "spam.py"],
            None,
            "duplicate switch on command line: --listen",
        ),
        (
            ["--listen", "8888", "spam.py"],
            "--connect 5678",
            "--listen and --connect are mutually exclusive",
        ),
        (
            ["--connect", "8888", "spam.py"],
            "--listen 5678",
            "--listen and --connect are mutually exclusive",
        ),
        (
            ["spam.py"],
            "--listen 5678 --connect 5679",
            "--listen and --connect are mutually exclusive",
        ),
        (
            ["--listen", "8888", "spam.py"],
            "--adapter-access-token credential-canary",
            "--adapter-access-token requires --connect",
        ),
        (
            ["--connect", "8888", "spam.py"],
            "--adapter-access-token credential-canary "
            "--adapter-access-token other-credential",
            "duplicate switch from environment: --adapter-access-token",
        ),
        (
            ["--listen", "8888", "spam.py"],
            "--parent-session-pid 1234",
            "--parent-session-pid requires --connect",
        ),
        (
            ["--pid", "1234"],
            "--listen 5678 --wait-for-client",
            "--pid does not support --wait-for-client",
        ),
        (
            ["--listen", "8888"],
            "spam.py arg",
            "duplicate switch from environment:",
        ),
    ],
)
def test_environment_parser_diagnostics(cli, args, extra_argv, error):
    with pytest.raises(ValueError) as raised:
        cli(args, extra_argv)

    assert error in str(raised.value)
    assert "credential-canary" not in str(raised.value)


@pytest.mark.parametrize(
    "command_target,environment_target,target_kind,target",
    [
        ([], "spam.py", "file", "spam.py"),
        ([], "-m spam", "module", "spam"),
        ([], "-c pass", "code", "pass"),
        ([], "--pid 0", "pid", 0),
        (["-m", "cli_module"], "-m ignored", "module", "cli_module"),
        (["-m", "cli_module"], "-c pass", "code", "pass"),
        (["-m", "cli_module"], "spam.py", "file", "spam.py"),
        (["cli.py"], "ignored.py ignored-argument", "file", "cli.py"),
    ],
)
def test_environment_targets_follow_switch_precedence(
    cli, command_target, environment_target, target_kind, target
):
    script_args = ["arg", "--listen"] if command_target else []
    argv, options = cli(
        ["--listen", "8888"] + command_target + script_args,
        environment_target + " --configure-subProcess False",
    )

    assert argv == script_args
    assert options == some.dict.containing(
        {
            "target_kind": target_kind,
            "target": target,
            "config": {"subProcess": False},
        }
    )


@pytest.mark.parametrize(
    "extra_argv,log_to",
    [
        ("--log-to $DEBUGPY_LITERAL_PATH", "$DEBUGPY_LITERAL_PATH"),
        ("--log-to %DEBUGPY_LITERAL_PATH%", "%DEBUGPY_LITERAL_PATH%"),
        ('--log-to "logs with spaces"', '"logs'),
        ("--log-to 'logs with spaces'", "'logs"),
    ],
    ids=["literal-dollar", "literal-percent", "double-quotes", "single-quotes"],
)
def test_environment_uses_whitespace_splitting(cli, monkeypatch, extra_argv, log_to):
    monkeypatch.setenv("DEBUGPY_LITERAL_PATH", "expanded-value")
    argv, options = cli(
        ["spam.py", "application-argument"],
        "\t--listen\t5678\n--configure-subProcess\r\nFalse\u2003"
        + extra_argv
        + " --log-to-stderr",
    )

    assert argv == ["application-argument"]
    assert options == some.dict.containing(
        {
            "target": "spam.py",
            "log_to": log_to,
            "log_to_stderr": True,
            "config": {"subProcess": False},
        }
    )


@pytest.mark.parametrize("source", ["command-line", "environment", "overridden"])
def test_cli_startup_redacts_access_tokens(monkeypatch, source):
    import debugpy
    from debugpy.server import process_name

    command_token = "command-credential-canary"
    environment_token = "environment-credential-canary"
    args = ["debugpy", "--connect", "5678"]
    if source != "environment":
        args += ["--adapter-access-token", command_token]
    extra_argv = ""
    if source != "command-line":
        extra_argv = "--adapter-access-token " + environment_token

    options = cli_module.Options()
    options.config = {}
    monkeypatch.setattr(cli_module, "options", options)
    monkeypatch.setattr(sys, "argv", args + ["-c", "pass"])
    monkeypatch.setenv("DEBUGPY_EXTRA_ARGV", extra_argv)
    monkeypatch.setattr(cli_module.api, "ensure_logging", lambda: None)
    monkeypatch.setattr(cli_module.api, "_config", dict(cli_module.api._config))
    settrace = Mock()
    monkeypatch.setattr(cli_module.api, "_settrace", settrace)
    monkeypatch.setattr(debugpy, "wait_for_client", lambda: None)
    monkeypatch.setattr(process_name, "set_execution_target", Mock())
    monkeypatch.setattr(cli_module.atexit, "register", lambda callback: None)
    monkeypatch.setattr(
        cli_module, "run_code", lambda: cli_module.start_debugging("-c")
    )
    output = io.StringIO()
    with log.LogFile("cli-token-redaction", output, close_file=False):
        cli_module.main()

    expected_token = environment_token if source == "environment" else command_token
    assert settrace.call_args.kwargs["client_access_token"] == expected_token
    assert os.environ["DEBUGPY_EXTRA_ARGV"] == extra_argv
    diagnostic = output.getvalue()
    assert "<redacted>" in diagnostic
    assert command_token not in diagnostic
    assert environment_token not in diagnostic


@pytest.mark.parametrize("explicit", [False, True])
def test_cli_environment_applies_configuration_and_preserves_argv(pyfile, explicit):
    @pyfile
    def app():
        import json
        import os
        import sys

        import debugpy
        from debugpy.server import api

        print(
            json.dumps(
                {
                    "address": debugpy.get_cli_options().address,
                    "subProcess": api._config["subProcess"],
                    "argv": sys.argv,
                    "extra_argv": os.environ["DEBUGPY_EXTRA_ARGV"],
                }
            )
        )

    env = os.environ.copy()
    env["DEBUGPY_EXTRA_ARGV"] = (
        "--listen invalid" if explicit else "--listen 0"
    ) + " --configure-subProcess False"
    args = ["--listen", "0", "--configure-subProcess", "True"] if explicit else []
    script_args = ["arg", "--listen", "--configure-subProcess", "application-value"]
    result = subprocess.run(
        [sys.executable, "-m", "debugpy", *args, app.strpath, *script_args],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "address": list(_expected_address("0")),
        "subProcess": explicit,
        "argv": [app.strpath] + script_args,
        "extra_argv": env["DEBUGPY_EXTRA_ARGV"],
    }


def test_cli_environment_preserves_remote_listen_policy():
    env = os.environ.copy()
    env.pop("DEBUGPY_ALLOW_REMOTE", None)
    env["DEBUGPY_EXTRA_ARGV"] = "--listen 0.0.0.0:0 --configure-subProcess False"
    result = subprocess.run(
        [sys.executable, "-m", "debugpy", "-c", 'print("application ran")'],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode != 0
    assert "Refusing to bind debugpy.listen() to non-loopback" in result.stderr
    assert "application ran" not in result.stdout


def test_adapter_access_token_documented_in_usage():
    # Regression for upstream debugpy#1927: the --adapter-access-token switch
    # must be advertised in the CLI usage text, not treated as an undocumented
    # internal-only option.
    from debugpy.server import cli

    assert "--adapter-access-token" in cli.HELP
    assert "--linux-attach-prefer-lldb" in cli.HELP


@pytest.mark.parametrize("prefer_lldb", ["", "cli", "env", "both"])
@pytest.mark.parametrize(
    "target_arg",
    [
        ["spam.py"],
        ["-m", "spam"],
        ["-c", "print(42)"],
        ["--pid", "1234"],
    ],
)
def test_linux_attach_prefer_lldb_parsing(cli, prefer_lldb, target_arg):
    args = ["--listen", "8888"]
    if prefer_lldb in ("cli", "both"):
        args += ["--linux-attach-prefer-lldb"]
    args += target_arg
    extra_argv = (
        "--linux-attach-prefer-lldb --linux-attach-prefer-lldb"
        if prefer_lldb == "both"
        else ("--linux-attach-prefer-lldb" if prefer_lldb == "env" else None)
    )

    _, options = cli(args, extra_argv)

    assert options["linux_attach_prefer_lldb"] is bool(prefer_lldb)


def test_linux_attach_prefer_lldb_runs_code_target():
    # Issue #395: --linux-attach-prefer-lldb must be accepted on non-PID targets
    # on any platform without failing CLI parsing.
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "debugpy",
            "--listen",
            "127.0.0.1:0",
            "--linux-attach-prefer-lldb",
            "-c",
            "print(42)",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["42"]


@pytest.mark.parametrize("prefer_lldb", [False, True])
def test_attach_to_pid_propagates_lldb_preference(monkeypatch, prefer_lldb):
    from debugpy.server import attach_to_pid as attach_module

    calls = []
    monkeypatch.setattr(
        attach_module,
        "attach",
        lambda **kwargs: calls.append((kwargs, dict(os.environ))),
    )
    options = cli_module.Options()
    options.mode = "connect"
    options.address = ("127.0.0.1", 5678)
    options.wait_for_client = False
    options.log_to = None
    options.adapter_access_token = None
    options.config = {"subProcess": False}
    options.linux_attach_prefer_lldb = prefer_lldb
    options.target = 4242
    monkeypatch.setattr(cli_module, "options", options)

    cli_module.attach_to_pid()

    assert len(calls) == 1
    kwargs, env_snapshot = calls[0]
    assert kwargs == {
        "pid": 4242,
        "mode": "connect",
        "address": ("127.0.0.1", 5678),
        "wait_for_client": False,
        "log_to": None,
        "adapter_access_token": None,
        "config": {"subProcess": False},
        "linux_attach_prefer_lldb": prefer_lldb,
    }
    assert "PYDEVD_ATTACH_PREFER_LLDB" not in env_snapshot


@pytest.mark.parametrize("already_suppressed", [False, True])
@pytest.mark.parametrize("fails", [False, True])
def test_environment_logging_only_suppresses_current_thread(
    monkeypatch, already_suppressed, fails
):
    from debugpy.server import tracing

    tracer = type(tracing.tracer)()
    monkeypatch.setattr(tracing, "tracer", tracer)
    engine = tracer._engine
    observed = []
    previous_state = engine.suspend_current_thread_tracing()
    if not already_suppressed:
        engine.resume_current_thread_tracing(False)

    def describe(header):
        assert header == "Test environment"
        assert engine.is_current_thread_tracing_suspended()
        peer = threading.Thread(
            target=lambda: observed.append(engine.is_current_thread_tracing_suspended())
        )
        peer.start()
        peer.join(5)
        assert not peer.is_alive()
        if fails:
            raise RuntimeError("environment logging failed")

    monkeypatch.setattr(cli_module.log, "describe_environment", describe)
    try:
        if fails:
            with pytest.raises(RuntimeError, match="environment logging failed"):
                cli_module._describe_environment_without_tracing("Test environment")
        else:
            cli_module._describe_environment_without_tracing("Test environment")
        assert observed == [False]
        assert engine.is_current_thread_tracing_suspended() is already_suppressed
    finally:
        engine.resume_current_thread_tracing(previous_state)


@pytest.mark.skipif(sys.version_info < (3, 12), reason="Requires sys.monitoring")
@pytest.mark.parametrize("transition", ["pause", "stop"])
def test_environment_logging_preserves_concurrent_monitoring_stop(
    monkeypatch, transition
):
    from sys import monitoring
    from debugpy.server import tracing
    from debugpy.server.tracing.monitoring_engine import MonitoringEngine

    state = type(tracing.tracer)()
    state._started = True
    engine = MonitoringEngine(state)
    monkeypatch.setattr(tracing, "tracer", SimpleNamespace(_engine=engine))
    masks = [0]
    monkeypatch.setattr(monitoring, "get_events", lambda tool_id: masks[-1])
    monkeypatch.setattr(
        monitoring, "set_events", lambda tool_id, events: masks.append(events)
    )
    monkeypatch.setattr(monitoring, "restart_events", lambda: None)

    def describe(header):
        if transition == "pause":
            state._pause_requested = True
        else:
            state._stop_coordinator.begin_stop_locked(Mock(id=1), None)
        engine.on_execution_state_changed()

    monkeypatch.setattr(cli_module.log, "describe_environment", describe)

    cli_module._describe_environment_without_tracing("Test environment")

    assert masks[-1] & monitoring.events.LINE


@pytest.mark.timeout(20)
def test_server_startup_skips_package_enumeration_and_heavy_imports(tmp_path):
    site_dir = tmp_path / "sitecustomize"
    site_dir.mkdir()
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    marker = tmp_path / "forbidden_startup.txt"

    (site_dir / "sitecustomize.py").write_text(
        "import os\n"
        "import sys\n"
        "\n"
        "_FORBIDDEN = {\n"
        "    'importlib.metadata',\n"
        "    'asyncio',\n"
        "    'concurrent.futures',\n"
        "    'debugpy.server.injection',\n"
        "    'shutil',\n"
        "    'uuid',\n"
        "}\n"
        "_marker = os.environ.get('DEBUGPY_TEST_STARTUP_MARKER')\n"
        "\n"
        "def _record(name):\n"
        "    with open(_marker, 'a', encoding='utf-8') as f:\n"
        "        f.write(name + '\\n')\n"
        "\n"
        "if _marker:\n"
        "    class _StartupImportWatcher:\n"
        "        def find_spec(self, fullname, path=None, target=None):\n"
        "            if fullname in _FORBIDDEN:\n"
        "                _record(fullname)\n"
        "            return None\n"
        "\n"
        "    sys.meta_path.insert(0, _StartupImportWatcher())\n"
        "    metadata = sys.modules.get('importlib.metadata')\n"
        "    if metadata is not None:\n"
        "        _orig = metadata.distributions\n"
        "        def _bad_distributions(*args, **kwargs):\n"
        "            _record('importlib.metadata.distributions')\n"
        "            return _orig(*args, **kwargs)\n"
        "        metadata.distributions = _bad_distributions\n",
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["DEBUGPY_LOG_DIR"] = str(logs_dir)
    env["DEBUGPY_TEST_STARTUP_MARKER"] = str(marker)
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{site_dir}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(site_dir)
    )

    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(15)
        port = listener.getsockname()[1]
        proc = subprocess.Popen(
            [
                sys.executable,
                "-Xfrozen_modules=off",
                "-m",
                "debugpy",
                "--connect",
                f"127.0.0.1:{port}",
                "--wait-for-client",
                "-c",
                "pass",
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        conn = None
        try:
            conn, _ = listener.accept()
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
            if conn is not None:
                conn.close()

    forbidden = (
        marker.read_text(encoding="utf-8").splitlines() if marker.exists() else []
    )
    assert forbidden == []

    log_files = list(logs_dir.glob("debugpy.server-*.log"))
    assert len(log_files) == 1
    log_text = log_files[0].read_text(encoding="utf-8")
    assert "Initial environment:" in log_text
    assert "System paths:" in log_text
    assert "Installed packages:" not in log_text
