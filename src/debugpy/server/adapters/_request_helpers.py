# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from __future__ import annotations

from debugpy.common.messaging import Request
from debugpy.server.tracing import Thread


def require_thread(request: Request, thread_id: int) -> Thread:
    thread = Thread.get(thread_id)
    if thread is None:
        raise request.isnt_valid(f'Unknown thread with "threadId":{thread_id}')
    return thread
