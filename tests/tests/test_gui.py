# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

import threading
from types import SimpleNamespace

from debugpy.server import gui


def test_main_thread_detection_falls_back_to_python_ident(monkeypatch):
    main = threading.main_thread()
    monkeypatch.setattr(main, "_native_id", None)
    session = gui.GuiSession(
        gui.GuiSettings(event_loop="tk"), SimpleNamespace(), SimpleNamespace()
    )

    assert session.can_pump_on()
    observed = []
    worker = threading.Thread(target=lambda: observed.append(session.can_pump_on()))
    worker.start()
    worker.join(5)
    assert not worker.is_alive()
    assert observed == [False]
