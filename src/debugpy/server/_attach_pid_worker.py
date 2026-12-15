# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Private fixed-backend helper. A protected owner descriptor is mandatory."""

import os
import sys


def _execute(descriptor, gate, pid_attach, cancelled):
    backend = descriptor["backend"]
    from_remote_exec = False
    try:
        if cancelled.is_set():
            raise RuntimeError("PID attach owner cancelled or became unavailable")
        if gate.process_identity(descriptor["pid"]) != descriptor["identity"]:
            raise ProcessLookupError("PID attach target identity changed")
        left = gate.remaining(descriptor["deadline"])
        if left is not None and left <= 0:
            raise TimeoutError("Original PID attach deadline expired")
        if backend == "remote_exec":
            from_remote_exec = True
            sys.remote_exec(descriptor["pid"], descriptor["script"])
        else:
            if (
                descriptor.get("inherited_action") != "native"
                or descriptor["decision"]["native_permitted"] is not True
            ):
                raise ValueError("Native worker requires inherited native permission")
            from debugpy.server.attach_to_pid import (
                _check_injection_target,
                _native_payload,
            )

            _check_injection_target(descriptor["pid"])
            from debugpy.server.injection import inject_code

            prefer_lldb = bool(descriptor.get("linux_attach_prefer_lldb", False))
            use_linux_lldb = sys.platform.startswith("linux") and prefer_lldb
            # A scheduled remote bootstrap can already be running on
            # the debugger-stopped thread before it reaches its claim.
            # Linux LLDB also spawns a deferred thread so bootstrap imports and
            # subprocess vfork calls run after ptrace detach rather than inside
            # EvaluateExpression (where PTRACE_O_TRACEVFORK aborts evaluation).
            start_new_thread = (
                descriptor.get("post_scheduling_recovery", False)
                and sys.platform != "win32"
            ) or use_linux_lldb
            detach_marker = None
            if start_new_thread and (sys.platform == "darwin" or use_linux_lldb):
                import tempfile

                marker_dir = os.path.dirname(descriptor["script"]) or None
                if marker_dir is not None and not os.path.isdir(marker_dir):
                    marker_dir = None
                fd, detach_marker = tempfile.mkstemp(
                    prefix="debugpy_lldb_detach_", suffix=".lock", dir=marker_dir
                )
                os.close(fd)
            payload_kwargs = {"start_new_thread": start_new_thread}
            inject_kwargs = {
                "show_debug_info": int(
                    os.getenv("DEBUGPY_ATTACH_BY_PID_DEBUG_INFO", "0")
                ),
                "expected_identity": descriptor["identity"],
                "deadline": descriptor["deadline"],
                "cancel_event": cancelled,
            }
            if prefer_lldb:
                inject_kwargs["prefer_lldb"] = True
            if detach_marker is not None:
                payload_kwargs["wait_for_unlink"] = detach_marker
                payload_kwargs["wait_timeout"] = (
                    2.0 if left is None else max(0.1, min(2.0, left))
                )
                inject_kwargs["detach_marker"] = detach_marker
            try:
                inject_code(
                    descriptor["pid"],
                    _native_payload(descriptor["script"], **payload_kwargs),
                    **inject_kwargs,
                )
            finally:
                if detach_marker is not None:
                    try:
                        os.unlink(detach_marker)
                    except FileNotFoundError:
                        pass
        return {"ok": True}
    except Exception as exc:
        import traceback

        traceback.print_exc()
        result = {
            "ok": False,
            "type": type(exc).__name__,
            "message": str(exc)
            .encode("utf-8", "replace")[:600]
            .decode("utf-8", "replace"),
            "from_remote_exec": from_remote_exec,
        }
        if backend == "remote_exec":
            failure = pid_attach.RemoteExecFailure(
                exc, from_remote_exec=from_remote_exec
            )
            result["facts"] = failure.facts._asdict()
        return result


def main():
    server_dir = os.path.dirname(os.path.abspath(__file__))
    # Filename launch adds server/ to sys.path, where inspect/ shadows stdlib inspect.
    if sys.path and os.path.normcase(os.path.realpath(sys.path[0])) == os.path.normcase(
        os.path.realpath(server_dir)
    ):
        del sys.path[0]
    sys.path.insert(0, os.path.dirname(os.path.dirname(server_dir)))
    import threading

    from debugpy.common import _pid_attach_gate as gate
    from debugpy.common import json, pid_attach

    if len(sys.argv) == 3 and sys.argv[1] == "--descriptor":
        path = sys.argv[2]
        try:
            with open(path, "rb") as stream:
                data = stream.read(65537)
        finally:
            os.unlink(path)
    elif len(sys.argv) == 1:
        data = sys.stdin.buffer.read(65537)
    else:
        raise ValueError("Invalid fixed PID attach worker invocation")
    if not data or len(data) > 65536:
        raise ValueError("Missing or oversized fixed PID attach worker descriptor")
    descriptor = json.loads(data)
    control = descriptor["control"]
    if (
        descriptor["backend"] not in ("remote_exec", "native")
        or descriptor["backend"] != control["candidate"]["backend"]
        or descriptor["pid"] != control["candidate"]["pid"]
        or descriptor["identity"] != control["candidate"]["identity"]
        or descriptor["deadline"] != control["deadline"]
    ):
        raise ValueError("Invalid fixed PID attach worker descriptor")
    gate.exchange(
        control,
        "worker_started",
        "worker",
        worker_pid=os.getpid(),
        worker_identity=gate.process_identity(os.getpid()),
    )
    stopped, cancelled = threading.Event(), threading.Event()

    def watch_owner():
        while not stopped.wait(0.1):
            try:
                gate.exchange(control, "worker_poll", "worker")
            except Exception:
                cancelled.set()
                return

    watcher = threading.Thread(
        target=watch_owner, name="PID helper owner watch", daemon=True
    )
    watcher.start()
    try:
        result = _execute(descriptor, gate, pid_attach, cancelled)
        gate.exchange(control, "worker_result", "worker", result=result)
    finally:
        stopped.set()
        watcher.join(1.1)
        if watcher.is_alive():
            raise RuntimeError("PID helper owner watch did not exit")


if __name__ == "__main__":
    main()
