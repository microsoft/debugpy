/* Copyright (c) Microsoft Corporation. All rights reserved.
 * Licensed under the MIT License. See LICENSE in the project root.
 */

#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <signal.h>
#ifndef MS_WINDOWS
#include <unistd.h>
#endif

static int deliver_interrupt(void *arg);

#if PY_VERSION_HEX < 0x030B0000
static void
PyThreadState_EnterTracing(PyThreadState *tstate)
{
    tstate->tracing++;
    tstate->cframe->use_tracing = 0;
}

static void
PyThreadState_LeaveTracing(PyThreadState *tstate)
{
    tstate->tracing--;
    int use_tracing = tstate->tracing == 0
        && (tstate->c_tracefunc != NULL || tstate->c_profilefunc != NULL);
    tstate->cframe->use_tracing = use_tracing;
}
#endif

static PyObject *
call_request(PyObject *request, const char *method, PyObject *arg)
{
    PyThreadState *tstate = PyThreadState_Get();
    /* Tracing readiness callbacks can livelock CPython 3.11 after a deferral. */
    PyThreadState_EnterTracing(tstate);
    PyObject *result = arg == NULL
        ? PyObject_CallMethod(request, method, NULL)
        : PyObject_CallMethod(request, method, "O", arg);
    PyThreadState_LeaveTracing(tstate);
    return result;
}

static void
report_failure(PyObject *request)
{
    PyObject *type = NULL, *value = NULL, *traceback = NULL;
    PyErr_Fetch(&type, &value, &traceback);
    PyErr_NormalizeException(&type, &value, &traceback);
    if (value != NULL) {
        PyObject *result = call_request(request, "_failed", value);
        if (result == NULL) {
            PyErr_WriteUnraisable(request);
        }
        Py_XDECREF(result);
    }
    else {
        PyErr_WriteUnraisable(request);
    }
    Py_XDECREF(type);
    Py_XDECREF(value);
    Py_XDECREF(traceback);
}

static void
defer_interrupt(PyObject *request)
{
    /* Python readiness retries need a fresh pending-call dispatch. Requeueing
     * here can livelock traced application signal handlers on CPython 3.11.
     */
    PyObject *result = call_request(request, "_defer", NULL);
    if (result == NULL) {
        report_failure(request);
    }
    Py_XDECREF(result);
}

static int
deliver_interrupt(void *arg)
{
    PyObject *request = (PyObject *)arg;
    PyObject *ready, *released;
    long signum = 0;
    if (PyThreadState_Get()->tracing != 0) {
#if defined(Py_GIL_DISABLED) || PY_VERSION_HEX >= 0x030E0000
        /* Free-threaded and CPython 3.14+ pending-call delivery can safely
         * remain pending until the active runtime callback returns.
         */
        Py_INCREF(request);
        if (Py_AddPendingCall(deliver_interrupt, request) != 0) {
            Py_DECREF(request);
            PyErr_SetString(PyExc_RuntimeError, "Main-thread pending-call queue is full");
            report_failure(request);
        }
#else
        /* On older GIL builds, requeueing from inside the pending-call drain can
         * keep this callback trapped while a tracing callback is active. Defer
         * through housekeeping, which schedules a fresh pending call after the
         * runtime callback returns.
         */
        defer_interrupt(request);
#endif
        Py_DECREF(request);
        return 0;
    }

    PyObject *lock = PyObject_GetAttrString(request, "_dispatch_lock");
    if (lock == NULL) {
        report_failure(request);
        Py_DECREF(request);
        return 0;
    }
    PyObject *acquired = call_request(lock, "acquire", NULL);
    if (acquired == NULL) {
        report_failure(request);
        Py_DECREF(lock);
        Py_DECREF(request);
        return 0;
    }
    Py_DECREF(acquired);

    /* A Python pending-call callback cannot raise without losing its exception
     * at the ctypes boundary. A trace callback cannot raise without losing the
     * trace hook. Keep this boundary native, and wait for both engines to leave
     * their runtime callback before delivering the signal.
     */
    ready = call_request(request, "_claim", NULL);
    if (ready == NULL) {
        report_failure(request);
        goto done;
    }
    if (ready == Py_False) {
        Py_DECREF(ready);
        defer_interrupt(request);
        goto done;
    }
    if (ready != Py_None) {
        signum = PyLong_AsLong(ready);
        if (signum != SIGINT
#ifndef MS_WINDOWS
            && signum != SIGTERM
#endif
        ) {
            signum = 0;
            if (!PyErr_Occurred()) {
                PyErr_SetString(PyExc_ValueError, "Unsupported interruption signal");
            }
            report_failure(request);
        }
    }
    Py_DECREF(ready);

done:
    /* A retry must wait until this callback has finished its Python calls. */
    released = call_request(lock, "release", NULL);
    if (released == NULL) {
        report_failure(request);
        signum = 0;
    }
    Py_XDECREF(released);
    Py_DECREF(lock);
    if (signum == SIGINT) {
        PyErr_SetInterrupt();
    }
#ifndef MS_WINDOWS
    else if (signum == SIGTERM && kill(getpid(), SIGTERM) < 0) {
        PyErr_SetFromErrno(PyExc_OSError);
        report_failure(request);
        signum = 0;
    }
#endif
    Py_DECREF(request);
    return signum != 0 ? PyErr_CheckSignals() : 0;
}

static PyObject *
queue_interrupt(PyObject *module, PyObject *request)
{
    if (PyThreadState_GetInterpreter(PyThreadState_Get()) != PyInterpreterState_Main()) {
        PyErr_SetString(
            PyExc_RuntimeError, "Main-thread interruption requires the main interpreter"
        );
        return NULL;
    }
    Py_INCREF(request);
    if (Py_AddPendingCall(deliver_interrupt, request) != 0) {
        Py_DECREF(request);
        PyErr_SetString(PyExc_RuntimeError, "Main-thread pending-call queue is full");
        return NULL;
    }
    Py_RETURN_NONE;
}

static PyMethodDef methods[] = {
    {"queue", queue_interrupt, METH_O, "Queue a cancellable main-thread interruption."},
    {NULL, NULL, 0, NULL},
};

static PyModuleDef_Slot slots[] = {
#if PY_VERSION_HEX >= 0x030C0000
    {Py_mod_multiple_interpreters, Py_MOD_MULTIPLE_INTERPRETERS_NOT_SUPPORTED},
#endif
#if PY_VERSION_HEX >= 0x030D0000
    {Py_mod_gil, Py_MOD_GIL_NOT_USED},
#endif
    {0, NULL},
};

static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT,
    "_interrupt",
    "Deliver a termination signal outside debugger tracing callbacks.",
    0,
    methods,
    slots,
    NULL,
    NULL,
    NULL,
};

PyMODINIT_FUNC
PyInit__interrupt(void)
{
    return PyModuleDef_Init(&module);
}
