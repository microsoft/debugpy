# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import functools

from debugpy.common import log, messaging, util

# Capabilities now lives in debugpy.common.capabilities so that both the
# adapter and the debuggee-resident server can share it without the server
# having to import the adapter package. Re-exported here for back-compat.
from debugpy.common.capabilities import Capabilities  # noqa: F401


ACCEPT_CONNECTIONS_TIMEOUT = 10


class ComponentNotAvailable(Exception):
    def __init__(self, type):
        super().__init__(f"{type.__name__} is not available")


class Component(util.Observable):
    """A component managed by a debug adapter: client, launcher, or debug server.

    Every component belongs to a Session, which is used for synchronization and
    shared data.

    Every component has its own message channel, and provides message handlers for
    that channel. All handlers should be decorated with @Component.message_handler,
    which ensures that Session is locked for the duration of the handler. Thus, only
    one handler is running at any given time across all components, unless the lock
    is released explicitly or via Session.wait_for().

    Components report changes to their attributes to Session, allowing one component
    to wait_for() a change caused by another component.
    """

    def __init__(self, session, stream=None, channel=None):
        assert (stream is None) ^ (channel is None)

        try:
            lock_held = session.lock.acquire(blocking=False)
            assert lock_held, "__init__ of a Component subclass must lock its Session"
        finally:
            session.lock.release()

        super().__init__()

        self.session = session

        if channel is None:
            stream.name = str(self)
            channel = messaging.JsonMessageChannel(stream, self)
            channel.start()
        else:
            channel.name = channel.stream.name = str(self)
            channel.handlers = self
        self.channel = channel
        self.is_connected = True

        # Do this last to avoid triggering useless notifications for assignments above.
        self.observers += [lambda *_: self.session.notify_changed()]

    def __str__(self):
        return f"{type(self).__name__}[{self.session.id}]"

    @property
    def client(self):
        return self.session.require_client()

    @property
    def launcher(self):
        return self.session.launcher

    @property
    def server(self):
        return self.session.server

    def wait_for(self, *args, **kwargs):
        return self.session.wait_for(*args, **kwargs)

    @staticmethod
    def message_handler(f=None, *, lock_session=True):
        """Applied to a message handler to automatically lock and unlock the session
        for its duration (when ``lock_session=True``), and to validate the session
        state.

        If the handler raises ComponentNotAvailable or JsonIOError, converts it to
        Message.cant_handle(). Transport failures after a request has been answered
        are logged without attempting another response.
        """
        if f is None:
            return functools.partial(
                Component.message_handler, lock_session=lock_session
            )

        @functools.wraps(f)
        def lock_and_handle(self, message):
            try:
                if lock_session:
                    with self.session:
                        return f(self, message)
                return f(self, message)
            except ComponentNotAvailable as exc:
                raise message.cant_handle("{0}", exc, silent=True)
            except messaging.MessageHandlingError as exc:
                if exc.cause is message:
                    raise
                else:
                    exc.propagate(message)
            except messaging.JsonIOError as exc:
                if message.is_request() and message.response is not None:
                    log.swallow_exception(
                        "{0} disconnected after responding to {1}.",
                        exc.stream.name,
                        message.describe(),
                        level="warning",
                    )
                    return None
                raise message.cant_handle(
                    "{0} disconnected unexpectedly", exc.stream.name, silent=True
                )

        return lock_and_handle

    def disconnect(self):
        with self.session:
            self.is_connected = False
            self.session.finalize("{0} has disconnected".format(self))
