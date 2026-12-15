/*
 * Copyright (c) Microsoft Corporation. All rights reserved.
 * Licensed under the MIT License. See LICENSE in the project root.
 *
 * Native DLL for attaching debugpy to a running Python process on Windows.
 *
 * This DLL is injected into the target process via CreateRemoteThread +
 * LoadLibrary. It acquires the Python GIL and executes Python code passed
 * via named shared memory.
 *
 * Targets Python 3.10+ (threading is always initialized since 3.7).
 *
 * Bootstrap execution stays on this DLL's worker thread. Running it as a
 * pending call on the importing main thread can expose partial modules.
 *
 * Build (MSVC):
 *   cl /LD /O2 /DBITS_64 attach.c /Fe:attach_amd64.dll
 *   cl /LD /O2 /DBITS_32 attach.c /Fe:attach_x86.dll
 *   cl /LD /O2 /DBITS_ARM64 attach.c /Fe:attach_arm64.dll
 *
 * Build (MinGW-w64):
 *   x86_64-w64-mingw32-gcc -shared -O2 -DBITS_64 attach.c -o attach_amd64.dll
 *   i686-w64-mingw32-gcc -shared -O2 -DBITS_32 attach.c -o attach_x86.dll
 */

#include <windows.h>
#include <psapi.h>
#include <stdio.h>
#include <string.h>

/* Layout must match the Python-side shared memory protocol. */
#define BUFSIZE 4096
#define Py_file_input 257

typedef struct {
    char code[BUFSIZE];
    LONG result;
    char error[BUFSIZE - sizeof(LONG) - sizeof(DWORD)];
    DWORD thread_id;
} AttachData;

/* Python C API typedefs - resolved dynamically via GetProcAddress */
typedef struct _object PyObject;
typedef int (*Py_IsInitialized_t)(void);
typedef int (*PyGILState_Ensure_t)(void);
typedef void (*PyGILState_Release_t)(int);
typedef PyObject *(*PyImport_AddModule_t)(const char *);
typedef PyObject *(*PyModule_GetDict_t)(PyObject *);
typedef PyObject *(*PyRun_StringFlags_t)(const char *, int, PyObject *, PyObject *, void *);
typedef PyObject *(*PyErr_GetRaisedException_t)(void);
typedef void (*PyErr_DisplayException_t)(PyObject *);
typedef void (*PyErr_Fetch_t)(PyObject **, PyObject **, PyObject **);
typedef void (*PyErr_NormalizeException_t)(PyObject **, PyObject **, PyObject **);
typedef void (*PyErr_Display_t)(PyObject *, PyObject *, PyObject *);
typedef PyObject *(*PyObject_Repr_t)(PyObject *);
typedef const char *(*PyUnicode_AsUTF8_t)(PyObject *);
typedef void (*Py_DecRef_t)(PyObject *);
typedef void (*PyErr_Clear_t)(void);

/*
 * Find the Python DLL loaded in the current process.
 * Scans loaded modules for pythonXY.dll or python3.dll.
 */
static HMODULE find_python_dll(void) {
    HMODULE modules[512];
    DWORD needed;
    char modname[MAX_PATH];
    unsigned int i, count;

    if (!EnumProcessModules(GetCurrentProcess(), modules, sizeof(modules), &needed)) {
        return NULL;
    }

    count = needed / sizeof(HMODULE);
    for (i = 0; i < count; i++) {
        if (GetModuleFileNameA(modules[i], modname, MAX_PATH)) {
            char *base = strrchr(modname, '\\');
            if (base) base++; else base = modname;

            /* Match pythonXY.dll (e.g., python312.dll, python314.dll) */
            if (_strnicmp(base, "python3", 7) == 0 && strstr(base, ".dll")) {
                /* Skip python3.dll (stable ABI shim) - we need pythonXY.dll */
                if (_stricmp(base, "python3.dll") != 0) {
                    return modules[i];
                }
            }
        }
    }
    return NULL;
}

/*
 * Read Python code from named shared memory and execute it.
 * The shared memory region is created by the injecting process.
 *
 * A separate Python thread state lets normal import locks wait for an
 * interrupted import to finish, without blocking the importing thread.
 * No callback into this DLL may remain queued when the worker unloads.
 */
static int run_code_from_shared_memory(void) {
    HMODULE python_dll;
    Py_IsInitialized_t py_is_initialized;
    PyGILState_Ensure_t gil_ensure;
    PyGILState_Release_t gil_release;
    PyImport_AddModule_t py_import_add_module;
    PyModule_GetDict_t py_module_get_dict;
    PyRun_StringFlags_t py_run_string;
    PyErr_GetRaisedException_t py_err_get_raised_exception;
    PyErr_DisplayException_t py_err_display_exception;
    PyErr_Fetch_t py_err_fetch;
    PyErr_NormalizeException_t py_err_normalize_exception;
    PyErr_Display_t py_err_display;
    PyObject_Repr_t py_object_repr;
    PyUnicode_AsUTF8_t py_unicode_as_utf8;
    Py_DecRef_t py_decref;
    PyErr_Clear_t py_err_clear;
    PyObject *main_module, *globals, *value, *exception, *representation;
    PyObject *exception_type = NULL, *exception_traceback = NULL;
    const char *message;
    int modern_exception_api;
    int gil_state;
    int result = 0;

    HANDLE hMapFile;
    AttachData *view;
    char shared_mem_name[64];

    /* Build shared memory name using our PID */
    snprintf(shared_mem_name, sizeof(shared_mem_name),
             "__debugpy_pid_code_to_run__%lu", (unsigned long)GetCurrentProcessId());

    /* Open the shared memory created by the injector */
    hMapFile = OpenFileMappingA(FILE_MAP_READ | FILE_MAP_WRITE, FALSE, shared_mem_name);
    if (hMapFile == NULL) {
        OutputDebugStringA("debugpy: Failed to open shared memory\n");
        return 1;
    }

    view = (AttachData *)MapViewOfFile(
        hMapFile, FILE_MAP_READ | FILE_MAP_WRITE, 0, 0, sizeof(AttachData));
    if (view == NULL) {
        CloseHandle(hMapFile);
        OutputDebugStringA("debugpy: Failed to map shared memory\n");
        return 2;
    }

    view->thread_id = GetCurrentThreadId();
    view->code[BUFSIZE - 1] = '\0';

    /* Find the Python DLL in this process */
    python_dll = find_python_dll();
    if (python_dll == NULL) {
        OutputDebugStringA("debugpy: Could not find Python DLL\n");
        strcpy_s(view->error, sizeof(view->error), "Could not find Python DLL");
        result = 3;
        goto done;
    }

    /* Resolve required Python C API functions */
    py_is_initialized = (Py_IsInitialized_t)GetProcAddress(python_dll, "Py_IsInitialized");
    gil_ensure = (PyGILState_Ensure_t)GetProcAddress(python_dll, "PyGILState_Ensure");
    gil_release = (PyGILState_Release_t)GetProcAddress(python_dll, "PyGILState_Release");
    py_import_add_module = (PyImport_AddModule_t)GetProcAddress(python_dll, "PyImport_AddModule");
    py_module_get_dict = (PyModule_GetDict_t)GetProcAddress(python_dll, "PyModule_GetDict");
    py_run_string = (PyRun_StringFlags_t)GetProcAddress(python_dll, "PyRun_StringFlags");
    py_err_get_raised_exception = (PyErr_GetRaisedException_t)GetProcAddress(python_dll, "PyErr_GetRaisedException");
    py_err_display_exception = (PyErr_DisplayException_t)GetProcAddress(python_dll, "PyErr_DisplayException");
    py_err_fetch = (PyErr_Fetch_t)GetProcAddress(python_dll, "PyErr_Fetch");
    py_err_normalize_exception = (PyErr_NormalizeException_t)GetProcAddress(python_dll, "PyErr_NormalizeException");
    py_err_display = (PyErr_Display_t)GetProcAddress(python_dll, "PyErr_Display");
    py_object_repr = (PyObject_Repr_t)GetProcAddress(python_dll, "PyObject_Repr");
    py_unicode_as_utf8 = (PyUnicode_AsUTF8_t)GetProcAddress(python_dll, "PyUnicode_AsUTF8");
    py_decref = (Py_DecRef_t)GetProcAddress(python_dll, "Py_DecRef");
    py_err_clear = (PyErr_Clear_t)GetProcAddress(python_dll, "PyErr_Clear");
    modern_exception_api = py_err_get_raised_exception && py_err_display_exception;

    if (!py_is_initialized || !gil_ensure || !gil_release ||
        !py_import_add_module || !py_module_get_dict || !py_run_string ||
        (!modern_exception_api && (!py_err_fetch || !py_err_normalize_exception || !py_err_display)) ||
        !py_object_repr || !py_unicode_as_utf8 || !py_decref || !py_err_clear) {
        OutputDebugStringA("debugpy: Failed to resolve Python API functions\n");
        strcpy_s(view->error, sizeof(view->error),
                 "Failed to resolve Python API functions");
        result = 4;
        goto done;
    }

    if (!py_is_initialized()) {
        OutputDebugStringA("debugpy: Python is not initialized in target process\n");
        strcpy_s(view->error, sizeof(view->error), "Python is not initialized");
        result = 5;
        goto done;
    }

    gil_state = gil_ensure();
    main_module = py_import_add_module("__main__");
    globals = main_module ? py_module_get_dict(main_module) : NULL;
    value = globals ? py_run_string(view->code, Py_file_input, globals, globals, NULL) : NULL;
    if (value) {
        py_decref(value);
    } else {
        result = -1;
        strcpy_s(view->error, sizeof(view->error),
                 "Python bootstrap failed; see target stderr for the original exception");
        if (modern_exception_api) {
            exception = py_err_get_raised_exception();
        } else {
            py_err_fetch(&exception_type, &exception, &exception_traceback);
            py_err_normalize_exception(&exception_type, &exception, &exception_traceback);
        }
        if (exception) {
            representation = py_object_repr(exception);
            if (representation) {
                message = py_unicode_as_utf8(representation);
                if (message) {
                    strncpy_s(view->error, sizeof(view->error), message, _TRUNCATE);
                }
                py_decref(representation);
            }
            py_err_clear();
            /* Unlike PyErr_Print, this does not terminate on SystemExit. */
            if (modern_exception_api) {
                py_err_display_exception(exception);
            } else {
                py_err_display(exception_type, exception, exception_traceback);
            }
            py_decref(exception);
        }
        if (exception_type) py_decref(exception_type);
        if (exception_traceback) py_decref(exception_traceback);
    }
    py_err_clear();
    gil_release(gil_state);

done:
    InterlockedExchange(&view->result, result);
    UnmapViewOfFile(view);
    CloseHandle(hMapFile);
    return result;
}

/*
 * DLL entry point. When loaded via CreateRemoteThread + LoadLibrary,
 * DLL_PROCESS_ATTACH fires in the context of the remote thread.
 * We spawn a new thread to avoid loader lock issues.
 */
static DWORD WINAPI attach_thread(LPVOID param) {
    int result;
    char event_name[64];
    HANDLE event;

    /* Wait for DllMain to return and release the loader lock.
     * Without this, EnumProcessModules may see an incomplete module list
     * because the loader lock is still held by the DLL_PROCESS_ATTACH call. */
    Sleep(200);

    result = run_code_from_shared_memory();

    /* Signal completion to the injector process */
    snprintf(event_name, sizeof(event_name),
             "__debugpy_pid_event__%lu", (unsigned long)GetCurrentProcessId());
    event = CreateEventA(NULL, FALSE, FALSE, event_name);
    if (event != NULL) {
        SetEvent(event);
        CloseHandle(event);
    }

    /* Unload ourselves so reattach is possible */
    FreeLibraryAndExitThread((HMODULE)param, (DWORD)result);
    return (DWORD)result;  /* not reached */
}

BOOL WINAPI DllMain(HINSTANCE hinstDLL, DWORD fdwReason, LPVOID lpvReserved) {
    if (fdwReason == DLL_PROCESS_ATTACH) {
        DWORD thread_id;
        HANDLE thread = CreateThread(NULL, 0, attach_thread, (LPVOID)hinstDLL, 0, &thread_id);
        if (!thread) {
            return FALSE;
        }
        CloseHandle(thread);
    }
    return TRUE;
}
