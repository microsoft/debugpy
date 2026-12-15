# debugpy - a debugger for Python

An implementation of the [Debug Adapter Protocol](https://microsoft.github.io/debug-adapter-protocol/) for Python 3.

[![PR validation](https://github.com/microsoft/debugpy/actions/workflows/pr-validation.yml/badge.svg?branch=main)](https://github.com/microsoft/debugpy/actions/workflows/pr-validation.yml?query=branch%3Amain)
[![GitHub](https://img.shields.io/badge/license-MIT-brightgreen.svg)](https://raw.githubusercontent.com/microsoft/debugpy/main/LICENSE)
[![PyPI](https://img.shields.io/pypi/v/debugpy.svg)](https://pypi.org/project/debugpy/)
[![PyPI](https://img.shields.io/pypi/pyversions/debugpy.svg)](https://pypi.org/project/debugpy/)

#### Coverage

| OS | Coverage |
|---|---|
| Windows | ![Azure DevOps coverage](https://img.shields.io/azure-devops/coverage/debugpy/debugpy/2) |
| Linux | ![Azure DevOps coverage](https://img.shields.io/azure-devops/coverage/debugpy/debugpy/3) |
| Mac | ![Azure DevOps coverage](https://img.shields.io/azure-devops/coverage/debugpy/debugpy/4) |

## `debugpy` CLI Usage

For full details, see the [Command Line Reference](https://github.com/microsoft/debugpy/wiki/Command-Line-Reference).

### Debugging a script file
To run a script file with debugging enabled, but without waiting for the client to attach (i.e. code starts executing immediately):
```console
-m debugpy --listen localhost:5678 myfile.py
```
To wait until the client attaches before running your code, use the `--wait-for-client` switch.
```console
-m debugpy --listen localhost:5678 --wait-for-client myfile.py
```
The hostname passed to `--listen` specifies the interface on which the debug adapter will be listening for connections from DAP clients. It can be omitted, with only the port number specified:
```console
-m debugpy --listen 5678 ...
```
in which case the default interface is 127.0.0.1.

To be able to attach from another machine, make sure that the adapter is listening on a public interface - using `0.0.0.0` will make it listen on all available interfaces:
```console
-m debugpy --listen 0.0.0.0:5678 myfile.py
```
This should only be done on secure networks, since anyone who can connect to the specified port can then execute arbitrary code within the debugged process.

To pass arguments to the script, just specify them after the filename. This works the same as with Python itself - everything up to  the filename is processed by debugpy, but everything after that becomes `sys.argv` of the running process.

### Debugging a module
To run a module, use the `-m` switch instead of filename:
```console
-m debugpy --listen localhost:5678 -m mymodule
```
Same as with scripts, command line arguments can be passed to the module by specifying them after the module name. All other debugpy switches work identically in this mode; in particular, `--wait-for-client` can be used to block execution until the client attaches.

### Attaching to a running process by ID
The following command injects the debugger into a process with a given PID that is running Python code. Once the command returns, a debugpy server is running within the process, as if that process was launched via `-m debugpy` itself.
```console
-m debugpy --listen localhost:5678 --pid 12345
```

### Ignoring subprocesses
The following command will ignore subprocesses started by the debugged process.
```console
-m debugpy --listen localhost:5678 --pid 12345 --configure-subProcess False
```


## Debug configuration

For settings passed by a DAP client in a `launch` or `attach` request (for example, in VS Code's `launch.json`), see the [Debug configuration settings](https://github.com/microsoft/debugpy/wiki/Debug-configuration-settings).

### Controlling thread suspension and stepping

Both of the following Boolean settings apply to `launch` and `attach` requests:

| Property | Default | Description |
|---|---|---|
| `stopAllThreadsOnSuspend` | `true` | When `true`, all threads are suspended when a breakpoint is hit. When `false`, only the thread that hit the breakpoint is suspended; other threads keep running. |
| `steppingResumesAllThreads` | `true` | When `true`, a step operation resumes all threads. When `false`, it resumes only the thread being stepped; other suspended threads remain suspended. |

For example, to keep background threads running while another thread is stopped at a breakpoint or being stepped:

```json
{
    "name": "Debug with background threads",
    "type": "debugpy",
    "request": "launch",
    "module": "my_module",
    "stopAllThreadsOnSuspend": false,
    "steppingResumesAllThreads": false
}
```

The debugger's Pause command still suspends all threads, regardless of `stopAllThreadsOnSuspend`. Setting `steppingResumesAllThreads` to `false` does not suspend threads that are already running.

These settings are supplied by the client when it launches or attaches, including when attaching to a process started with the debugpy CLI. They are not supported by the CLI's `--configure-<name>` switches or by `debugpy.configure()`.

## `debugpy` Import usage

For full details, see the [API reference](https://github.com/microsoft/debugpy/wiki/API-Reference).

### Embedded Python hosts
`debugpy.listen()` uses `sys.executable` to start the debug adapter by default. If Python is embedded in another application, set the path to a Python interpreter before starting the listener:
```python
import debugpy
debugpy.configure(python="/path/to/python")
debugpy.listen(("localhost", 5678))
```

### Enabling debugging
At the beginning of your script, import debugpy, and call `debugpy.listen()` to start the debug adapter, passing a `(host, port)` tuple as the first argument.
```python
import debugpy
debugpy.listen(("localhost", 5678))
...
```
As with the `--listen` command line switch, hostname can be omitted, and defaults to `"127.0.0.1"`:
```python
debugpy.listen(5678)
...
```

### Waiting for the client to attach
Use the `debugpy.wait_for_client()` function to block program execution until the client is attached.
```python
import debugpy
debugpy.listen(5678)
debugpy.wait_for_client()  # blocks execution until client is attached
...
```

### `breakpoint()` function
Where available, debugpy supports the standard `breakpoint()` function for programmatic breakpoints. Use `debugpy.breakpoint()` function to get the same behavior when `breakpoint()` handler installed by debugpy is overridden by another handler. If the debugger is attached when either of these functions is invoked, it will pause execution on the calling line, as if it had a breakpoint set. If there's no client attached, the functions do nothing, and the code continues to execute normally.
```python
import debugpy
debugpy.listen(...)

while True:
    ...
    breakpoint()  # or debugpy.breakpoint()
    ...
```

### `trigger_exception_handler()` function
`debugpy.trigger_exception_handler(e)` starts post-mortem debugging of a caught exception, similar in spirit to `pdb.post_mortem()`: if a client is attached, it pauses execution as if the exception were uncaught. Pass an exception, a `(type, value, traceback)` tuple, or nothing inside an except block to use the current exception. On resume the program continues as normal; if no client is attached the call does nothing, like `breakpoint()`.

By default (`as_uncaught=True`) the stop respects the exception breakpoint configuration in the debugger UI: if breaking on uncaught exceptions isn't enabled, or its filters exclude the exception, nothing happens. Pass `as_uncaught=False` to stop unconditionally. Since the traceback has already been unwound, you can inspect frames and evaluate expressions at the stop, but not step through the code that raised.

```python
import debugpy
debugpy.listen(...)

...
def risky_function():
    raise ValueError("threw an exception")
try:
    risky_function()
except Exception as e:
    debugpy.trigger_exception_handler(e)
```

## Debugger logging

To enable debugger internal logging via CLI, the `--log-to` switch can be used:
```console
-m debugpy --log-to path/to/logs ...
```

When using the API, the same can be done with `debugpy.log_to()`:
```py
debugpy.log_to('path/to/logs')
debugpy.listen(...)
```
`debugpy.log_to()` must be called before `debugpy.configure()`, `debugpy.listen()` or `debugpy.connect()`.

In both cases, the environment variable `DEBUGPY_LOG_DIR` can also be set to the same effect.

When logging is enabled, debugpy will create several log files with names matching `debugpy*.log` in the specified directory, corresponding to different components of the debugger. When subprocess debugging is enabled, separate logs are created for every subprocess.
