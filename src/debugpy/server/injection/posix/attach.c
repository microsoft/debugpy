/*
 * Copyright (c) Microsoft Corporation. All rights reserved.
 * Licensed under the MIT License. See LICENSE in the project root.
 *
 * Native shared library for attaching debugpy to a running Python process
 * on Linux and macOS.
 *
 * This library is loaded into the target process via dlopen() from gdb
 * (Linux) or lldb (macOS). The DoAttach function is then called directly
 * to acquire the Python GIL and execute Python code.
 *
 * Targets Python 3.10+.
 *
 * Based on the approach from pydevd (linux_and_mac/attach.cpp),
 * significantly simplified for modern Python versions.
 *
 * Build (Linux):
 *   gcc -shared -fPIC -O2 -nostartfiles attach.c -o attach_linux_amd64.so
 *
 * Build (macOS):
 *   gcc -dynamiclib -fPIC -O2 -nostartfiles attach.c -o attach_x86_64.dylib
 *   gcc -dynamiclib -fPIC -O2 -nostartfiles -arch arm64 attach.c -o attach_arm64.dylib
 */

#include <stdio.h>
#include <dlfcn.h>
#include <stdbool.h>

/* Python C API typedefs - resolved dynamically via dlsym */
typedef int (*Py_IsInitialized_t)(void);
typedef int (*PyGILState_Ensure_t)(void);
typedef void (*PyGILState_Release_t)(int);
typedef int (*PyRun_SimpleString_t)(const char *);

/*
 * Main entry point called from gdb/lldb after this library is dlopen'd
 * into the target Python process.
 *
 * Since we're loaded into a running Python process, the Python symbols
 * are already available via RTLD_DEFAULT (dlopen(NULL, ...)).
 *
 * Parameters:
 *   is_debug: Debug build flag (unused, kept for API compat with pydevd)
 *   command:  Python code string to execute
 *   show_debug_info: If non-zero, print diagnostic messages to stdout
 *
 * Returns: 0 on success, non-zero error code on failure
 */
int DoAttach(bool is_debug, const char *command, bool show_debug_info)
{
    void *module;
    Py_IsInitialized_t py_is_initialized;
    PyGILState_Ensure_t gil_ensure;
    PyGILState_Release_t gil_release;
    PyRun_SimpleString_t py_run_simple_string;
    int gil_state;
    int result;

    (void)is_debug;  /* unused */

    /* Get a handle to resolve Python symbols from the current process */
    module = dlopen(NULL, RTLD_LAZY);
    if (module == NULL) {
        if (show_debug_info) {
            fprintf(stderr, "debugpy: dlopen(NULL) failed: %s\n", dlerror());
        }
        return 1;
    }

    /* Resolve required Python C API functions */
    py_is_initialized = (Py_IsInitialized_t)dlsym(module, "Py_IsInitialized");
    gil_ensure = (PyGILState_Ensure_t)dlsym(module, "PyGILState_Ensure");
    gil_release = (PyGILState_Release_t)dlsym(module, "PyGILState_Release");
    py_run_simple_string = (PyRun_SimpleString_t)dlsym(module, "PyRun_SimpleString");

    if (!py_is_initialized || !gil_ensure || !gil_release || !py_run_simple_string) {
        if (show_debug_info) {
            fprintf(stderr, "debugpy: Failed to resolve Python API functions\n");
        }
        return 2;
    }

    if (!py_is_initialized()) {
        if (show_debug_info) {
            fprintf(stderr, "debugpy: Python is not initialized in target process\n");
        }
        return 3;
    }

    /* Acquire GIL - safe on Python 3.7+ where threading is always initialized */
    gil_state = gil_ensure();

    /* Execute the injected Python code */
    result = py_run_simple_string(command);

    /* Release the GIL */
    gil_release(gil_state);

    if (show_debug_info) {
        fprintf(stderr, "debugpy: DoAttach completed with result=%d\n", result);
    }

    return result;
}
