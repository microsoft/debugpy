# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

from debugpy.server.tracing.interrupts import MainThreadInterrupt

def queue(request: MainThreadInterrupt) -> None: ...
