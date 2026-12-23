# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
from pathlib import Path
import signal
import subprocess
import sys
import textwrap
import time
from threading import Event
from types import SimpleNamespace

import pytest


_DEBUGGEE_WITH_CHILD = textwrap.dedent("""
    import os
    from pathlib import Path
    import sys
    import time

    if os.fork() == 0:
        draining = Path(sys.argv[1])
        deadline = time.monotonic() + 10
        while not draining.exists():
            assert time.monotonic() < deadline, "launcher did not start draining output"
            time.sleep(0.01)
        assert os.tcgetpgrp(0) == os.getpgrp(), "descendant lost the foreground"
        print("descendant read", repr(os.read(0, 2)), flush=True)
""")
_EXIT_PROMPT = b"Press Enter to continue"


def _drive_launcher(scenario, scratch):
    import fcntl
    import termios

    if scenario == "non_tty":
        _run_debuggee(scenario, scratch, None)
        return

    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    previous_pgrp = os.tcgetpgrp(0)
    assert previous_pgrp == os.getpgrp()

    if scenario in {"background_prompt", "handed_off"}:
        # Keep the original group alive while the launcher runs in a separate group.
        subprocess.run(
            [sys.executable, __file__, scenario, scratch, str(previous_pgrp)],
            check=True,
            timeout=17,
        )
        return
    _run_debuggee(scenario, scratch, previous_pgrp)


def _run_debuggee(scenario, scratch, previous_pgrp):
    from debugpy import launcher
    from debugpy.common import messaging
    from debugpy.launcher import debuggee, output

    if scenario in {"background_prompt", "handed_off"}:
        os.setpgrp()
    launcher_pgrp = os.getpgrp()
    expected_pgrp = launcher_pgrp if scenario == "handed_off" else previous_pgrp
    signal.signal(signal.SIGTTIN, signal.SIG_IGN)
    signal.alarm(15)

    terminated = Event()
    foreground_on_exit = []

    def send_event(event, body=None):
        if event == "exited" and expected_pgrp is not None:
            foreground_on_exit.append(os.tcgetpgrp(0))
        elif event == "terminated":
            terminated.set()

    launcher.channel = SimpleNamespace(send_event=send_event)
    program = [sys.executable, "-c", "pass"]
    if scenario == "killed":
        program[-1] = "import time; time.sleep(10)"
    elif scenario == "handed_off":
        program[-1] = f"import os; os.tcsetpgrp(0, {launcher_pgrp})"
    elif scenario in {"exit_prompt", "background_prompt", "non_tty"}:
        debuggee.wait_on_exit_predicates.append(lambda code: code == 0)
    elif scenario == "captured_child":
        draining = Path(scratch) / "draining"
        program = [sys.executable, "-c", _DEBUGGEE_WITH_CHILD, str(draining)]
        wait_for_output = output.wait_for_remaining_output

        def on_drain():
            draining.touch()
            wait_for_output()

        output.wait_for_remaining_output = on_drain

    if scenario == "failed_exec":
        try:
            debuggee.spawn(
                "debuggee", [str(Path(scratch) / "missing")], os.environ, False
            )
        except messaging.MessageHandlingError:
            pass
        else:
            raise AssertionError("launch of missing executable did not fail")
    else:
        debuggee.spawn("debuggee", program, os.environ, scenario == "captured_child")
        if scenario == "killed":
            debuggee.kill()
        assert terminated.wait(10), "launcher did not send terminated"
        if expected_pgrp is not None:
            assert foreground_on_exit == [expected_pgrp]

    if expected_pgrp is not None:
        assert os.tcgetpgrp(0) == expected_pgrp
    if scenario in {"normal", "killed", "failed_exec"}:
        assert os.read(0, 2) == b"x\n"


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX terminal job control")
@pytest.mark.parametrize(
    "scenario",
    [
        "normal",
        "killed",
        "exit_prompt",
        "background_prompt",
        "handed_off",
        "captured_child",
        "failed_exec",
    ],
)
def test_launcher_restores_terminal(scenario, tmp_path):
    import pty
    import termios

    output_path = tmp_path / "driver-output"
    master, slave = pty.openpty()
    driver = None
    try:
        try:
            # Darwin drains the controlling terminal on session leader exit.
            # Don't queue echo on the unread master; capture driver output separately.
            attrs = termios.tcgetattr(slave)
            attrs[3] &= ~(termios.ECHO | termios.ECHONL)
            termios.tcsetattr(slave, termios.TCSANOW, attrs)
            if scenario != "exit_prompt":
                os.write(master, b"x\n")
            with output_path.open("wb") as output:
                driver = subprocess.Popen(
                    [sys.executable, __file__, scenario, str(tmp_path)],
                    stdin=slave,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
        finally:
            os.close(slave)
        if scenario == "exit_prompt":
            deadline = time.monotonic() + 10
            while _EXIT_PROMPT not in (output := output_path.read_bytes()):
                assert driver.poll() is None and time.monotonic() < deadline, (
                    f"launcher did not display the exit prompt: {output!r}"
                )
                time.sleep(0.01)
            with pytest.raises(subprocess.TimeoutExpired):
                driver.wait(timeout=0.25)
            os.write(master, b"\n")
        returncode = driver.wait(timeout=20)
    finally:
        os.close(master)
        if driver is not None and driver.poll() is None:
            driver.kill()
            driver.wait(timeout=5)

    output = output_path.read_bytes()
    assert returncode == 0, output.decode(errors="replace")
    if scenario == "background_prompt":
        assert _EXIT_PROMPT not in output
    elif scenario == "captured_child":
        assert b"descendant read b'x\\n'" in output


@pytest.mark.skipif(os.name != "posix", reason="uses the POSIX launcher test driver")
def test_launcher_does_not_wait_on_exit_with_non_tty_stdin(tmp_path):
    output_path = tmp_path / "driver-output"
    with (
        output_path.open("wb") as output,
        subprocess.Popen(
            [sys.executable, __file__, "non_tty", str(tmp_path)],
            stdin=subprocess.PIPE,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        ) as driver,
    ):
        try:
            # Keep the pipe open without input so a stray read cannot return EOF.
            returncode = driver.wait(timeout=10)
        finally:
            if driver.poll() is None:
                driver.kill()
                driver.wait(timeout=5)

    output = output_path.read_bytes()
    assert returncode == 0, output.decode(errors="replace")
    assert _EXIT_PROMPT not in output


def test_launcher_describes_environment_before_connecting_without_packages(monkeypatch):
    from debugpy import launcher
    from debugpy.common import log
    from debugpy.launcher import __main__ as launcher_main, debuggee

    events = []
    monkeypatch.setattr(sys, "argv", ["launcher", "127.0.0.1:43210", "--", "app.py"])
    monkeypatch.setattr(debuggee, "process", None)
    monkeypatch.setattr(
        log, "to_file", lambda *, prefix: events.append(("to_file", prefix))
    )
    monkeypatch.setattr(
        log,
        "describe_environment",
        lambda header, *, package_description=None: events.append(
            ("describe_environment", header, package_description)
        ),
    )

    def fake_connect(host, port, adapter_uid=None):
        events.append(("connect", host, port))
        launcher.channel = SimpleNamespace(wait=lambda: events.append(("wait",)))

    monkeypatch.setattr(launcher, "connect", fake_connect)
    monkeypatch.setattr(launcher, "channel", None)

    launcher_main.main()

    assert events == [
        ("to_file", "debugpy.launcher"),
        ("describe_environment", "debugpy.launcher startup environment:", ""),
        ("connect", "127.0.0.1", 43210),
        ("wait",),
    ]


@pytest.mark.timeout(20)
def test_launcher_startup_skips_wmi_and_package_enumeration(tmp_path):
    import socket
    import debugpy

    site_dir = tmp_path / "sitecustomize"
    site_dir.mkdir()
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    marker = tmp_path / "forbidden_calls.txt"

    (site_dir / "sitecustomize.py").write_text(
        textwrap.dedent(f"""\
            import importlib.metadata
            import platform
            import sys
            from pathlib import Path

            marker = Path({str(marker)!r})

            def _record(name):
                with marker.open("a", encoding="utf-8") as f:
                    f.write(name + "\\n")

            if "launcher" in " ".join(sys.argv):
                _orig_distributions = importlib.metadata.distributions
                def _bad_distributions(*args, **kwargs):
                    _record("importlib.metadata.distributions")
                    return _orig_distributions(*args, **kwargs)
                importlib.metadata.distributions = _bad_distributions

                if sys.platform == "win32":
                    _orig_platform = platform.platform
                    def _bad_platform(*args, **kwargs):
                        _record("platform.platform")
                        return _orig_platform(*args, **kwargs)
                    platform.platform = _bad_platform

                    _orig_machine = platform.machine
                    def _bad_machine(*args, **kwargs):
                        _record("platform.machine")
                        return _orig_machine(*args, **kwargs)
                    platform.machine = _bad_machine
        """),
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["DEBUGPY_LOG_DIR"] = str(logs_dir)
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{site_dir}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(site_dir)
    )
    launcher_dir = str(Path(debugpy.__file__).resolve().parent / "launcher")

    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(15)
        port = listener.getsockname()[1]
        proc = subprocess.Popen(
            [sys.executable, launcher_dir, str(port), "--", "script.py"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            conn, _ = listener.accept()
            with conn:
                # The launcher first verifies who holds this end of the connection, so
                # only close it once the launcher responds to a message from it.
                body = b'{"seq": 1, "type": "request", "command": "terminate"}'
                conn.sendall(b"Content-Length: %d\r\n\r\n" % len(body) + body)
                conn.settimeout(15)
                conn.recv(65536)
            stdout, stderr = proc.communicate(timeout=15)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

    assert proc.returncode == 0, stdout.decode(errors="replace") + stderr.decode(
        errors="replace"
    )
    assert not marker.exists(), marker.read_text(encoding="utf-8")

    (launcher_log,) = logs_dir.glob("debugpy.launcher-*.log")
    log_text = launcher_log.read_text(encoding="utf-8")
    env_pos = log_text.index("debugpy.launcher startup environment:")
    connect_pos = log_text.index("Connecting to adapter at 127.0.0.1:")
    assert env_pos < connect_pos
    assert "System paths:" in log_text
    assert "Installed packages:" not in log_text


if __name__ == "__main__":
    if len(sys.argv) == 4:
        _run_debuggee(sys.argv[1], sys.argv[2], int(sys.argv[3]))
    else:
        _drive_launcher(sys.argv[1], sys.argv[2])
