# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Tests for the wxPython event loop integration in pydevd's pydev_ipython.inputhook."""

import sys
from types import SimpleNamespace

import pytest

from debugpy._vendored import vendored

with vendored("pydevd"):
    from pydev_ipython.inputhook import InputHookManager


@pytest.fixture
def fake_wx(monkeypatch):
    app = SimpleNamespace()
    wx = SimpleNamespace(GetApp=lambda: app)
    monkeypatch.setitem(sys.modules, "wx", wx)
    monkeypatch.setitem(
        sys.modules, "pydev_ipython.inputhookwx", SimpleNamespace(inputhook_wx=object())
    )
    # Python 3.12 removed distutils, so it cannot be imported unless setuptools provides it.
    monkeypatch.setitem(sys.modules, "distutils", None)
    return wx, app


def test_enable_wx_without_distutils(fake_wx):
    wx, app = fake_wx
    wx.__version__ = "4.2.1"
    assert InputHookManager().enable_wx() is app


def test_enable_wx_rejects_old_wxpython(fake_wx):
    wx, _ = fake_wx
    wx.__version__ = "2.6.4"
    with pytest.raises(ValueError, match="requires wxPython >= 2.8"):
        InputHookManager().enable_wx()
