# Debug Python programs that run with uv

Start debugpy in the Python environment that uv creates for your program.
Then attach a debugger client. You do not need to add debugger calls to
the program.

## Select a command

| What you usually run | What to give debugpy | Where to set the breakpoint |
|---|---|---|
| An installed command with `uv tool run` | `--console-script` and the registered command name | The entry function in the installed Python package |
| `uv run python -m package` | `-m package` | The module entry point, such as `package/__main__.py` |
| `uv run python script.py` | The script path | The script file |
| `uv run --script script.py` with inline dependencies | The script path, after you export its dependencies | The script file |
| A wrapper that passes arguments to Python | `-m debugpy` before the child program in the wrapper arguments | The child program |

Use a free local port. The examples use `5678`. Keep the listener on
`127.0.0.1`. Replace `/path/to/debugpy.whl` with a debugpy wheel that matches
your interpreter. Put your program arguments after the program target.

The module, file, inline-dependency, and wrapper examples work with
debugpy `2.0.0a1`. The installed command needs a build with
`--console-script`. The published `2.0.0a1` wheel does not contain this option.

### Installed console command

Replace the tool wheel path and the registered command name:

```shell
uv tool run --from /path/to/debugpy.whl --with /path/to/tool.whl debugpy --listen 127.0.0.1:5678 --wait-for-client --console-script tool-name arg1
```

Use the command name from the package metadata. The name can differ from
the package or module name. Open the installed Python file from the uv
environment before you attach. Set a breakpoint in that file, not in the
launcher that uv generates for the command.

### Python module or script file

Run the command from the directory where you normally run the module or script.

```shell
uv run --with /path/to/debugpy.whl python -m debugpy --listen 127.0.0.1:5678 --wait-for-client -m package arg1
uv run --with /path/to/debugpy.whl python -m debugpy --listen 127.0.0.1:5678 --wait-for-client script.py arg1
```

The first `-m` starts debugpy. The second `-m` tells debugpy to start your
module. To debug a file, give debugpy the file path instead of the second `-m`.

### Script with inline dependencies

Export the dependencies from the script's inline metadata. Use the same
Python version and package sources that you use for the plain command.
This example uses Python 3.12. Change `3.12` to match your script.

```shell
uv export --script script.py --no-hashes --output-file script-requirements.txt
uv run --no-project --isolated --python 3.12 --with /path/to/debugpy.whl --with-requirements script-requirements.txt python -m debugpy --listen 127.0.0.1:5678 --wait-for-client script.py arg1
```

The debug command does not read the inline metadata. The export supplies
the dependencies. The `--python` option selects the interpreter.
`--no-project` ignores the surrounding project's Python requirement and
dependencies, and `--isolated` keeps the command out of an existing
virtual environment.

Do not add `python -m debugpy` after `uv run --script script.py`.
uv runs the script directly and passes those words to it as arguments.

### Wrapper that starts a Python child

Use this method if the wrapper lets you specify the Python child's arguments.
The example assumes the wrapper runs `[sys.executable, *args]` and returns
the child's exit code.

```shell
uv run --with /path/to/debugpy.whl python wrapper.py -m debugpy --listen 127.0.0.1:5678 --wait-for-client script.py arg1
```

The wrapper runs normally. The child starts debugpy in the same uv
environment and runs the script. This method does not apply if the wrapper
does not let you change the child's command.

## Attach from VS Code

1. Run one of the commands above. Keep its terminal open.
2. Set a breakpoint in the file that the Python process uses.
3. Add this configuration to `.vscode/launch.json`. Use the same port as in
   the command.

   ```json
   {
     "version": "0.2.0",
     "configurations": [
       {
         "name": "Attach to Python started by uv",
         "type": "debugpy",
         "request": "attach",
         "connect": {
           "host": "127.0.0.1",
           "port": 5678
         },
         "justMyCode": false
       }
     ]
   }
   ```

4. Select **Attach to Python started by uv** in **Run and Debug**. Press
   **F5**. The program waits for the client before it runs your code.

### Start and attach with one F5

To start the installed console command and attach in one step, save this
background task in `.vscode/tasks.json`. Replace the wheel paths, command
name, and program arguments as in the console command example.

```json
{
  "version": "2.0.0",
  "tasks": [
    {
      "label": "Start uv console command",
      "type": "process",
      "command": "uv",
      "args": [
        "tool", "run", "--from", "/path/to/debugpy.whl",
        "--with", "/path/to/tool.whl", "debugpy",
        "--listen", "127.0.0.1:5678", "--wait-for-client", "--log-to-stderr",
        "--console-script", "tool-name", "arg1"
      ],
      "isBackground": true,
      "problemMatcher": {
        "owner": "debugpy",
        "pattern": {
          "regexp": "^(.+):(\\d+): (.+)$",
          "file": 1,
          "line": 2,
          "message": 3
        },
        "background": {
          "activeOnStart": true,
          "beginsPattern": "sys\\.argv before parsing:",
          "endsPattern": "Adapter is accepting incoming client connections on 127\\.0\\.0\\.1:5678\\s*$"
        }
      }
    }
  ]
}
```

In the attach configuration above, add
`"preLaunchTask": "Start uv console command"`. Set the breakpoint and press
**F5** without starting the command separately. If you change the port, update
`--listen`, `endsPattern`, and `connect.port` together.

`--log-to-stderr` lets the [background problem matcher](https://code.visualstudio.com/docs/debugtest/tasks#_background-watching-tasks)
see when the client listener is ready. VS Code attaches on that log line,
not when uv starts or when the task exits. `--wait-for-client` holds the
program until VS Code attaches.

## Automatic subprocess debugging

These commands start debugpy explicitly. They do not change automatic
subprocess debugging. In an isolated `uv tool run` environment without
debugpy, a debugged Python parent did not receive a child debug session.
The tool ran, but the debugger bootstrap could not import debugpy inside
that environment.

We did not test `pipx`, attach by process ID, or VS Code starting an MCP server.
