# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import io
from unittest.mock import MagicMock, Mock

import pytest

from debugpy.server.adapters._core import Adapter


@pytest.fixture
def redirector():
    adapter = Adapter.__new__(Adapter)
    adapter.channel = MagicMock()
    adapter._output_redirection_active = False
    return Adapter._RedirectToOutputEvent(adapter, "stdout", "utf-8", io.StringIO())


def test_output_redirect_supports_context_manager(redirector):
    # User code such as `with sys.stdout: ...` (e.g. bandit) must keep working
    # while debugging. See https://github.com/microsoft/debugpy/issues/1406.
    with redirector as s:
        assert s is redirector
        written = s.write("hello")
    assert written == len("hello")

    # Exiting the `with` block must not close the shared debug output stream.
    assert redirector.closed is False
    assert redirector.write("world") == len("world")


def test_output_redirect_behaves_like_iobase(redirector):
    assert redirector.writable() is True
    assert redirector.readable() is False
    assert redirector.seekable() is False
    assert redirector.isatty() is False
    assert redirector.closed is False
    with pytest.raises(io.UnsupportedOperation):
        redirector.fileno()


@pytest.mark.parametrize("channel_present", [False, True])
def test_captured_redirector_does_not_write_to_new_session(
    monkeypatch, channel_present
):
    original = io.StringIO()
    old_adapter = Adapter.__new__(Adapter)
    old_adapter.channel = MagicMock() if channel_present else None
    old_adapter._output_redirection_active = False
    new_adapter = Adapter.__new__(Adapter)
    new_adapter.channel = MagicMock()
    monkeypatch.setattr(Adapter, "instance", new_adapter)
    monkeypatch.setattr(
        Adapter, "connected_event", Mock(is_set=Mock(return_value=True))
    )
    redirector = Adapter._RedirectToOutputEvent(
        old_adapter, "stdout", "utf-8", original
    )

    assert redirector.write("late cleanup") == len("late cleanup")
    assert original.getvalue() == "late cleanup"
    if old_adapter.channel is not None:
        old_adapter.channel.send_event.assert_not_called()
    new_adapter.channel.send_event.assert_not_called()
