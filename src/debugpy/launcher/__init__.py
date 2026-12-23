# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

__all__ = []


adapter_host = None
"""The host on which adapter is running and listening for incoming connections
from the launcher and the servers."""

channel = None
"""DAP message channel to the adapter."""

ADAPTER_ACCEPT_TIMEOUT = 10
"""How long to wait, in seconds, for the adapter to accept the connection, so that
the owner of its end of the connection can be verified."""


def connect(host, port, adapter_uid=None):
    from debugpy.common import log, messaging, sockets
    from debugpy.launcher import handlers

    global channel, adapter_host
    assert channel is None
    assert adapter_host is None

    log.info("Connecting to adapter at {0}:{1}", host, port)

    ipv6 = host.count(":") > 1
    sock = sockets.create_client(ipv6)
    sock.connect((host, port))
    try:
        _verify_adapter_user(sock, adapter_uid)
    except Exception:
        sockets.close_socket(sock)
        raise
    adapter_host = host

    stream = messaging.JsonIOStream.from_socket(sock, "Adapter")
    channel = messaging.JsonMessageChannel(stream, handlers=handlers)
    channel.start()


def _verify_adapter_user(sock, adapter_uid):
    """On Linux, other local users can listen on the adapter's port as soon as the
    adapter stops listening on it. Check that the adapter end of the connection is
    owned by the user that the adapter said it runs as, by the user that the launcher
    runs as, or by root.
    """
    import os
    import sys
    import time

    from debugpy.common import sockets

    if sys.platform != "linux":
        return

    allowed = {0, os.geteuid()}
    if adapter_uid is not None and adapter_uid >= 0:
        allowed.add(adapter_uid)

    # Until the adapter accepts the connection, no process holds its end yet, so
    # its owner can't be determined.
    deadline = time.monotonic() + ADAPTER_ACCEPT_TIMEOUT
    while True:
        _, uid = sockets.get_peer_socket_info(sock)
        if uid is None or uid in allowed:
            return
        if uid != -1 or time.monotonic() >= deadline:
            user = "an unknown user" if uid < 0 else f"UID {uid}"
            raise RuntimeError(f"Adapter runs as {user}, which isn't allowed.")
        time.sleep(0.01)
