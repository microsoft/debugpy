# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Code injection for attaching debugpy to running Python processes.

This module provides platform-specific mechanisms to inject Python code into
a running process. This is the fallback mechanism when sys.remote_exec()
(Python 3.14+) is not available.

The injection uses:
- **Linux**: gdb to dlopen a native library and call DoAttach()
- **macOS**: lldb to dlopen a native library and call DoAttach()
- **Windows**: CreateRemoteThread + LoadLibrary DLL injection

Note: Native libraries (.so, .dylib, .dll) must be compiled and placed in the
`binaries/` subdirectory for injection to work.
"""

from pathlib import Path

from debugpy.server.injection.inject import inject_code

__all__ = ["has_native_attach_libraries", "inject_code"]


def has_native_attach_libraries() -> bool:
    binaries = Path(__file__).with_name("binaries")
    return any(
        binary.suffix in {".so", ".dylib", ".dll"} and binary.is_file()
        for binary in binaries.glob("attach_*")
    )
