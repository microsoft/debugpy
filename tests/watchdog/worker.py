# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""The IPC worker and independent orphan-cleanup guardian."""

# This code runs in a separate process, and should not import pytest or tests!
# Do not import debugpy on top level, either - sys.path needs to be fixed first -
# this is done in main().

import collections
import json
import psutil
import sys


ProcessInfo = collections.namedtuple("ProcessInfo", ["process", "name"])


def main(tests_pid, log_filename):
    from debugpy.common import log, messaging

    # log.stderr_levels |= {"info"}
    log.timestamp_format = "06.3f"
    log_file = log.to_file(filename=log_filename)

    stream = messaging.JsonIOStream.from_stdio(f"tests-{tests_pid}")
    log.info("Spawned WatchDog-{0} for tests-{0}", tests_pid)
    stream.write_json(["watchdog", log_file.filename])

    try:
        stop = False
        while not stop:
            try:
                message = stream.read_json()
            except Exception:
                break

            command = message[0]
            args = message[1:]

            if command == "stop":
                assert not args
                stop = True

            elif command == "register_spawn":
                pid, name = args
                pid = int(pid)

                log.info(
                    "WatchDog-{0} registering spawned process {1} (pid={2})",
                    tests_pid,
                    name,
                    pid,
                )
            elif command == "unregister_spawn":
                pid, name = args
                pid = int(pid)

                log.info(
                    "WatchDog-{0} unregistering spawned process {1} (pid={2})",
                    tests_pid,
                    name,
                    pid,
                )
            else:
                raise AssertionError(f"Unknown watchdog command: {command!r}")

            stream.write_json(["ok"])

    except Exception as exc:
        stream.write_json(["error", str(exc)])
        log.reraise_exception()

    finally:
        try:
            stream.close()
        except Exception:
            log.swallow_exception()

        log.info("WatchDog-{0} exiting", tests_pid)


def cleanup_processes(registrations):
    from debugpy.common import log

    errors = []
    leftover_processes = {proc for proc, _ in registrations if proc.is_running()}
    for proc in tuple(leftover_processes):
        try:
            leftover_processes.update(proc.children(recursive=True))
        except psutil.NoSuchProcess:
            pass
        except psutil.Error as exc:
            log.swallow_exception("Could not enumerate children of {0}:", proc.pid)
            errors.append(f"Could not enumerate children of {proc.pid}: {exc!r}")

    for proc in leftover_processes:
        log.warning("Watchdog killing orphaned test child process (pid={0})", proc.pid)
        try:
            proc.kill()
        except psutil.NoSuchProcess:
            pass
        except psutil.Error as exc:
            log.swallow_exception("Could not kill orphan process {0}:", proc.pid)
            errors.append(f"Could not kill orphan process {proc.pid}: {exc!r}")

    _, alive = psutil.wait_procs(leftover_processes, timeout=5)
    if alive:
        error = f"Orphan processes did not exit: {[proc.pid for proc in alive]!r}"
        log.error("{0}", error)
        errors.append(error)
    return errors


def guard(tests_pid, tests_created, registry_filename, log_filename):
    from debugpy.common import log, messaging

    log.timestamp_format = "06.3f"
    log.to_file(filename=log_filename)
    try:
        tests_process = psutil.Process(tests_pid)
        if tests_process.create_time() != tests_created:
            tests_process = None
    except psutil.NoSuchProcess:
        tests_process = None

    stream = messaging.JsonIOStream.from_stdio(f"tests-{tests_pid} guardian")
    stream.write_json(["guardian"])
    stream.close()

    while tests_process is not None and tests_process.is_running():
        try:
            if tests_process.status() in (psutil.STATUS_DEAD, psutil.STATUS_ZOMBIE):
                break
            tests_process.wait(0.1)
        except psutil.NoSuchProcess:
            break
        except psutil.TimeoutExpired:
            continue

    with open(registry_filename, encoding="utf-8") as f:
        records = json.load(f)
    registrations = []
    for record in records:
        try:
            process = psutil.Process(record["pid"])
            if process.create_time() == record["created"]:
                registrations.append(ProcessInfo(process, record["name"]))
        except psutil.NoSuchProcess:
            pass
    errors = cleanup_processes(registrations)
    if errors:
        raise RuntimeError("\n".join(errors))
    log.info("Watchdog guardian for tests-{0} exiting", tests_pid)


if __name__ == "__main__":
    if sys.argv[1] == "--guardian":
        guard(int(sys.argv[2]), float(sys.argv[3]), sys.argv[4], sys.argv[5])
    else:
        main(int(sys.argv[1]), sys.argv[2])
