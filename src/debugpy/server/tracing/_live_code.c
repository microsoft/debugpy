/* Copyright (c) Microsoft Corporation. All rights reserved.
 * Licensed under the MIT License. See LICENSE in the project root.
 */

#define PY_SSIZE_T_CLEAN
#include <Python.h>

#define MAX_CODES 65536

static PyMutex watcher_mutex = {0};
static int watcher_id = -1;
static PyObject *watcher_callback = NULL;
static Py_tss_t watcher_reentry_tss = Py_tss_NEEDS_INIT;

static int
code_watcher_callback(PyCodeEvent event, PyCodeObject *co)
{
    if (event != PY_CODE_EVENT_CREATE || co == NULL) {
        return 0;
    }
    if (Py_IsFinalizing() || PyThread_tss_get(&watcher_reentry_tss) != NULL) {
        return 0;
    }
    PyMutex_Lock(&watcher_mutex);
    PyObject *callback = Py_XNewRef(watcher_callback);
    PyMutex_Unlock(&watcher_mutex);
    if (callback == NULL) {
        return 0;
    }

    PyObject *saved_exc = PyErr_GetRaisedException();
    (void)PyThread_tss_set(&watcher_reentry_tss, (void *)1);
    PyObject *res = PyObject_CallOneArg(callback, (PyObject *)co);
    (void)PyThread_tss_set(&watcher_reentry_tss, NULL);
    if (res == NULL) {
        PyErr_Clear();
    } else {
        Py_DECREF(res);
    }
    PyErr_SetRaisedException(saved_exc);
    Py_DECREF(callback);
    return 0;
}

static PyObject *
set_code_watcher(PyObject *module, PyObject *callback)
{
    if (Py_Version < 0x030E0800) {
        PyErr_SetString(
            PyExc_RuntimeError,
            "Live code discovery requires CPython 3.14.8 or later"
        );
        return NULL;
    }
    if (callback != Py_None && !PyCallable_Check(callback)) {
        PyErr_SetString(PyExc_TypeError, "callback must be callable or None");
        return NULL;
    }

    PyObject *old_callback = NULL;
    int active = 0;
    PyMutex_Lock(&watcher_mutex);
    if (callback == Py_None) {
        old_callback = watcher_callback;
        watcher_callback = NULL;
        if (watcher_id >= 0) {
            if (PyCode_ClearWatcher(watcher_id) < 0) {
                PyErr_Clear();
            }
            watcher_id = -1;
        }
    } else {
        if (watcher_id < 0) {
            watcher_id = PyCode_AddWatcher(code_watcher_callback);
            if (watcher_id < 0) {
                PyErr_Clear();
            }
        }
        if (watcher_id >= 0) {
            old_callback = watcher_callback;
            watcher_callback = Py_NewRef(callback);
            active = 1;
        }
    }
    PyMutex_Unlock(&watcher_mutex);
    Py_XDECREF(old_callback);
    return PyBool_FromLong(active);
}

struct snapshot {
    PyObject **codes;
    Py_ssize_t count;
    int overflow;
};

static int
collect_code(PyObject *object, void *arg)
{
    struct snapshot *snapshot = arg;
    if (PyCode_Check(object)) {
        if (snapshot->count == MAX_CODES) {
            snapshot->overflow = 1;
            return 0;
        }
        snapshot->codes[snapshot->count++] = Py_NewRef(object);
    }
    return 1;
}

static void
free_snapshot(struct snapshot *snapshot, Py_ssize_t start)
{
    for (Py_ssize_t i = start; i < snapshot->count; ++i) {
        Py_DECREF(snapshot->codes[i]);
    }
    PyMem_RawFree(snapshot->codes);
    snapshot->codes = NULL;
    snapshot->count = 0;
}

static int
collect_live_codes(struct snapshot *snapshot)
{
    /* cp314t wheels can be installed on patch releases that skip frozen objects. */
    if (Py_Version < 0x030E0800) {
        PyErr_SetString(PyExc_RuntimeError, "Live code discovery requires CPython 3.14.8 or later");
        return -1;
    }
    snapshot->codes = PyMem_RawMalloc(MAX_CODES * sizeof(PyObject *));
    snapshot->count = 0;
    snapshot->overflow = 0;
    if (snapshot->codes == NULL) {
        PyErr_NoMemory();
        return -1;
    }
    /* The free-threaded visitor holds the interpreter stopped, including for
     * frozen GC objects. Do not allocate, decref, or call Python there. */
    PyUnstable_GC_VisitObjects(collect_code, snapshot);

    if (snapshot->overflow) {
        free_snapshot(snapshot, 0);
        PyErr_SetString(PyExc_OverflowError, "Too many live code objects for debugpy discovery");
        return -1;
    }
    return 0;
}

static PyObject *
snapshot_codes(PyObject *module, PyObject *unused)
{
    struct snapshot snapshot = {NULL, 0, 0};
    if (collect_live_codes(&snapshot) < 0) {
        return NULL;
    }

    PyObject *result = PyList_New(snapshot.count);
    if (result == NULL) {
        free_snapshot(&snapshot, 0);
        return NULL;
    }
    for (Py_ssize_t i = 0; i < snapshot.count; ++i) {
        PyList_SET_ITEM(result, i, snapshot.codes[i]);
    }
    PyMem_RawFree(snapshot.codes);
    return result;
}

static PyObject *
snapshot_codes_by_filename(PyObject *module, PyObject *unused)
{
    struct snapshot snapshot = {NULL, 0, 0};
    if (collect_live_codes(&snapshot) < 0) {
        return NULL;
    }

    PyObject *by_filename = PyDict_New();
    if (by_filename == NULL) {
        free_snapshot(&snapshot, 0);
        return NULL;
    }

    for (Py_ssize_t i = 0; i < snapshot.count; ++i) {
        PyCodeObject *code = (PyCodeObject *)snapshot.codes[i];
        PyObject *filename = code->co_filename;
        if (filename == NULL) {
            Py_DECREF(code);
            continue;
        }
        PyObject *bucket = NULL;
        int found = PyDict_GetItemRef(by_filename, filename, &bucket);
        if (found < 0) {
            Py_DECREF(by_filename);
            free_snapshot(&snapshot, i);
            return NULL;
        }
        if (found == 0) {
            bucket = PyList_New(0);
            if (bucket == NULL) {
                Py_DECREF(by_filename);
                free_snapshot(&snapshot, i);
                return NULL;
            }
            if (PyDict_SetItem(by_filename, filename, bucket) < 0) {
                Py_DECREF(bucket);
                Py_DECREF(by_filename);
                free_snapshot(&snapshot, i);
                return NULL;
            }
        }
        int rc = PyList_Append(bucket, (PyObject *)code);
        Py_DECREF(bucket);
        Py_DECREF(code);
        if (rc < 0) {
            Py_DECREF(by_filename);
            free_snapshot(&snapshot, i + 1);
            return NULL;
        }
    }
    PyMem_RawFree(snapshot.codes);
    return by_filename;
}

static PyMethodDef methods[] = {
    {"snapshot_codes", snapshot_codes, METH_NOARGS, "Snapshot live code objects."},
    {
        "snapshot_codes_by_filename",
        snapshot_codes_by_filename,
        METH_NOARGS,
        "Snapshot live code objects grouped by co_filename.",
    },
    {
        "set_code_watcher",
        set_code_watcher,
        METH_O,
        "Register or clear the live code creation callback.",
    },
    {NULL, NULL, 0, NULL},
};

static PyModuleDef_Slot slots[] = {
    {Py_mod_multiple_interpreters, Py_MOD_MULTIPLE_INTERPRETERS_NOT_SUPPORTED},
    {Py_mod_gil, Py_MOD_GIL_NOT_USED},
    {0, NULL},
};

static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT,
    "_live_code",
    NULL,
    0,
    methods,
    slots,
    NULL,
    NULL,
    NULL,
};

PyMODINIT_FUNC
PyInit__live_code(void)
{
    if (!PyThread_tss_is_created(&watcher_reentry_tss)) {
        if (PyThread_tss_create(&watcher_reentry_tss) != 0) {
            return NULL;
        }
    }
    return PyModuleDef_Init(&module);
}
