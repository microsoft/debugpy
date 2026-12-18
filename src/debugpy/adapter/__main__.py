# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import argparse
import atexit
import codecs
import locale
import os
import socket
import sys

_TEST_ADAPTER_ACK_TIMEOUT = 50

# WARNING: debugpy and submodules must not be imported on top level in this module,
# and should be imported locally inside main() instead.


def main(args=None):
    if args is None:
        args = _parse_argv(sys.argv)

    # If we're talking DAP over stdio, stderr is not guaranteed to be read from,
    # so disable it to avoid the pipe filling and locking up. This must be done
    # as early as possible, before the logging module starts writing to it.
    if args.port is None:
        sys.stderr = stderr = open(os.devnull, "w")
        atexit.register(stderr.close)

    from debugpy.common import log

    if args.port is None:
        log.redirect_stderr(sys.stderr)

    from debugpy import adapter, common
    from debugpy.common import json, sockets
    from debugpy.adapter import clients, servers, sessions

    if args.for_server is not None:
        if os.name == "posix":
            for stdio in (sys.stdout, sys.stderr):
                if stdio is not None:
                    try:
                        stdio.flush()
                    except (OSError, ValueError):
                        pass

            # On POSIX, we need to leave the process group and its session, and then
            # daemonize properly by double-forking (first fork already happened when
            # this process was spawned).
            # NOTE: if process is already the session leader, then
            # setsid would fail with `operation not permitted`
            if os.getsid(os.getpid()) != os.getpid():
                os.setsid()
            if os.fork() != 0:
                sys.exit(0)

        _detach_stdio(keep_stderr=args.log_stderr)

        # Report the final, daemonized PID before opening any listener sockets.
        _report_test_adapter()

    if args.log_stderr:
        log.stderr.levels |= {"info", "warning", "error"}
    if args.log_dir is not None:
        log.log_dir = args.log_dir

    log.to_file(prefix="debugpy.adapter")
    log.describe_environment(
        "debugpy.adapter startup environment:",
        package_description="" if args.for_server is not None else None,
    )

    servers.access_token = args.server_access_token
    servers.spawned_by_server = args.for_server is not None
    if args.for_server is None:
        adapter.access_token = codecs.encode(os.urandom(32), "hex").decode("ascii")

    host = args.host if args.host is not None else sockets.get_default_localhost()
    endpoints = {}
    try:
        client_host, client_port = clients.serve(host, args.port)
    except Exception as exc:
        if args.for_server is None:
            raise
        endpoints = {"error": "Can't listen for client connections: " + str(exc)}
    else:
        endpoints["client"] = {"host": client_host, "port": client_port}

    if args.for_server is not None:
        try:
            localhost = sockets.get_default_localhost()
            server_host, server_port = servers.serve(localhost)
        except Exception as exc:
            endpoints = {"error": "Can't listen for server connections: " + str(exc)}
        else:
            endpoints["server"] = {"host": server_host, "port": server_port}

        log.info(
            "Sending endpoints info to debug server at localhost:{0}:\n{1}",
            args.for_server,
            json.repr(endpoints),
        )

        try:
            localhost = sockets.get_default_localhost()
            sock = sockets.create_client_for_host(localhost)
            try:
                sock.settimeout(common.PROCESS_SPAWN_TIMEOUT)
                sock.connect((localhost, args.for_server))
                sock.sendall(json.dumps(endpoints).encode("utf-8"))
                # Delimit the JSON with EOF, but keep reading for the receipt.
                sock.shutdown(socket.SHUT_WR)
                if sock.recv(1) != b"\x06":
                    raise RuntimeError(
                        "Debug server did not acknowledge adapter endpoints"
                    )
            finally:
                sockets.close_socket(sock)
        except Exception:
            log.reraise_exception("Error sending endpoints info to debug server:")

        if "error" in endpoints:
            log.error("Couldn't set up endpoints; exiting.")
            sys.exit(1)

    listener_file = os.getenv("DEBUGPY_ADAPTER_ENDPOINTS")
    if listener_file is not None:
        log.info(
            "Writing endpoints info to {0!r}:\n{1}", listener_file, json.repr(endpoints)
        )

        def delete_listener_file():
            log.info("Listener ports closed; deleting {0!r}", listener_file)
            try:
                os.remove(listener_file)
            except Exception:
                log.swallow_exception(
                    "Failed to delete {0!r}", listener_file, level="warning"
                )
            else:
                log.info("Deleted endpoints info file {0!r}", listener_file)

        try:
            with open(listener_file, "w") as f:
                atexit.register(delete_listener_file)
                print(json.dumps(endpoints), file=f)
        except Exception:
            log.reraise_exception("Error writing endpoints info to file:")

    if args.port is None:
        clients.Client("stdio")

    # These must be registered after the one above, to ensure that the listener sockets
    # are closed before the endpoint info file is deleted - this way, another process
    # can wait for the file to go away as a signal that the ports are no longer in use.
    atexit.register(servers.stop_serving)
    atexit.register(clients.stop_serving)

    servers.wait_until_disconnected()
    log.info("All debug servers disconnected; waiting for remaining sessions...")

    sessions.wait_until_ended()
    log.info("All debug sessions have ended; exiting.")


def _detach_stdio(*, keep_stderr=False):
    streams = (
        (sys.stdin, sys.stdout) if keep_stderr else (sys.stdin, sys.stdout, sys.stderr)
    )
    for stdio in streams:
        if stdio is not None:
            try:
                stdio.close()
            except (OSError, ValueError):
                pass

    if os.name != "posix":
        return

    # Closing sys.std* only closes Python's wrapper (closefd=False), leaving
    # OS FDs 0/1/2 attached to inherited pipes. Redirect them to /dev/null so
    # callers see EOF and FDs 0/1/2 are not reclaimed by sockets or files.
    target_fds = (0, 1) if keep_stderr else (0, 1, 2)
    devnull_fd = os.open(os.devnull, os.O_RDWR)
    try:
        for fd in target_fds:
            if devnull_fd == fd:
                os.set_inheritable(fd, True)
            else:
                os.dup2(devnull_fd, fd)
    finally:
        if devnull_fd not in target_fds:
            os.close(devnull_fd)


def _report_test_adapter():
    owner = os.getenv("DEBUGPY_TEST_ADAPTER_OWNER")
    if owner is None:
        return

    from debugpy.common import json, messaging, sockets

    owner = json.loads(owner)
    pid = os.getpid()
    with sockets.create_client() as sock:
        sock.settimeout(5)
        sock.connect(("127.0.0.1", owner["port"]))
        stream = messaging.JsonIOStream.from_socket(sock, "test adapter owner")
        sock.settimeout(5)
        try:
            stream.write_json({"pid": pid, "token": owner["token"]})
            # The test tracker must pin the process identity before replying.
            sock.settimeout(_TEST_ADAPTER_ACK_TIMEOUT)
            if stream.read_json() != {"pid": pid}:
                raise RuntimeError("Test adapter ownership was not acknowledged")
        finally:
            stream.close()


def _parse_argv(argv):
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--for-server", type=int, metavar="PORT", help=argparse.SUPPRESS
    )

    parser.add_argument(
        "--port",
        type=int,
        default=None,
        metavar="PORT",
        help="start the adapter in debugServer mode on the specified port",
    )

    parser.add_argument(
        "--host",
        type=str,
        metavar="HOST",
        help="start the adapter in debugServer mode on the specified host",
    )

    parser.add_argument(
        "--access-token", type=str, help="access token expected from the server"
    )

    parser.add_argument(
        "--server-access-token", type=str, help="access token expected by the server"
    )

    parser.add_argument(
        "--log-dir",
        type=str,
        metavar="DIR",
        help="enable logging and use DIR to save adapter logs",
    )

    parser.add_argument(
        "--log-stderr", action="store_true", help="enable logging to stderr"
    )

    args = parser.parse_args(argv[1:])

    if args.port is None:
        if args.log_stderr:
            parser.error("--log-stderr requires --port")
        if args.for_server is not None:
            parser.error("--for-server requires --port")

    return args


if __name__ == "__main__":
    if "debugpy" not in sys.modules:
        # Load the copy selected by the adapter path without promoting its
        # parent (possibly site-packages) ahead of the standard library.
        adapter_dir = os.path.dirname(os.path.abspath(__file__))
        # Directory execution adds its path even in safe-path mode. Filename
        # execution may resolve symlinks before adding the script's directory.
        path_prepended = __spec__ is not None or not (
            sys.flags.isolated or getattr(sys.flags, "safe_path", False)
        )
        if path_prepended and sys.path:
            path0 = os.path.abspath(sys.path[0])
            if os.path.normcase(path0) in (
                os.path.normcase(adapter_dir),
                os.path.normcase(os.path.dirname(os.path.realpath(__file__))),
            ):
                adapter_dir = path0
                del sys.path[0]

        import importlib.util

        init_path = os.path.join(os.path.dirname(adapter_dir), "__init__.py")
        spec = importlib.util.spec_from_file_location("debugpy", init_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load debugpy from {init_path}")
        package = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = package
        spec.loader.exec_module(package)

    # Apply OS-global and user-specific locale settings.
    try:
        locale.setlocale(locale.LC_ALL, "")
    except Exception:
        # On POSIX, locale is set via environment variables, and this can fail if
        # those variables reference a non-existing locale. Ignore and continue using
        # the default "C" locale if so.
        pass

    main()
