# Windows DAP behavior parity

This is the bounded functional comparison from
[issue 337](https://github.com/microsoft/debugpy2/issues/337). It compares
observable DAP behavior, not timing or the public issue backlog.

## Tested configuration

- Windows 11 build 26300, AMD64; the same CPython 3.14.6 x64 (MSC v.1944)
  executable ran both debuggers.
- Clean source checkouts: debugpy2 `0792b90c94ad51652b124594c543480709f7ae72`
  (reports version `2`) and debugpy v1.8.22
  `e2208059db34fa1055c809ff0b303ae1cf1868d7`.
- Both debuggers used their defaults, with `justMyCode: true` and
  `subProcess: false`. Live debuggee inspection confirmed the selected
  interpreter and source package, debugpy2's `MonitoringEngine` with active
  `debugpy` monitoring events, and upstream's active `pydevd` monitoring tool.
- Launch used `internalConsole`; socket attach used the debugger's native
  `listen(("127.0.0.1", 0))` followed by `wait_for_client()` in an owned process.
  No editor or attach-to-PID was involved.

## Replay launch and reattach

Save these files as `launch.py` and `reattach.py` in a fresh private artifacts
directory outside both debugger checkouts.

```python
def compute():
    number = 4
    label = 'case'
    result = number + 2
    result += 1
    try:
        raise ValueError(f'{label}:{result}')
    except ValueError as caught:
        print(f'caught {caught}', flush=True)
    return result

print(f'result {compute()}', flush=True)
```

```python
import debugpy
import sys
value = 7
done = False
debugpy.breakpoint()
value += 5
debugpy.wait_for_client()
debugpy.breakpoint()
while not done:
    debugpy.breakpoint()
sys.stdout.buffer.write(f'after reattach: {value}\n'.encode('ascii'))
sys.stdout.buffer.flush()
```

With the debugpy engineering toolset available, replay the supported
`breakpoint_launch` and `attach_reattach` cases using its `debugpy_compare`
operation. Set the paths in this PowerShell 7 example to the two clean pinned
checkouts, the toolset, the exact shared debugger interpreter, a provisioned
automation interpreter for the toolset, and the fresh artifacts directory:

```powershell
$Target = 'C:\src\debugpy2-pinned'
$Reference = 'C:\src\debugpy-v1.8.22'
$Pack = 'C:\tools\debugpy-eng'
$Python = 'C:\pythons\3.14.6\python.exe'
$AutomationPython = 'C:\pythons\automation\python.exe'
$Artifacts = 'C:\debugpy-parity\run-01'

function Read-Fixture($Name) {
    (Get-Content -LiteralPath (Join-Path $Artifacts $Name) -Raw).Replace("`r`n", "`n").TrimEnd("`n") + "`n"
}

$cases = [ordered]@{
    'native-launch' = @{
        kind = 'breakpoint_launch'; name = 'Windows parity: launch, inspect locals, continue'
        source = (Read-Fixture 'launch.py'); breakpoint_line = 4
        evaluations = @{ number = '4'; label = "'case'" }
    }
    'native-reattach' = @{
        kind = 'attach_reattach'; name = 'Windows parity: nonterminating socket disconnect and reattach'
        source = (Read-Fixture 'reattach.py'); first_pause_line = 6; second_pause_line = 9
        first_evaluations = @{ value = '7' }; second_evaluations = @{ value = '12' }
        finish_expression = 'done = True'; expected_stdout = "after reattach: 12`n"
    }
}

foreach ($name in $cases.Keys) {
    $argsFile = Join-Path $Artifacts "$name.json"
    @{
        scenario = $cases[$name]; output = $name; timeout = 60
        target_revision = '0792b90c94ad51652b124594c543480709f7ae72'
        reference_revision = 'e2208059db34fa1055c809ff0b303ae1cf1868d7'
    } | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $argsFile -Encoding utf8NoBOM
    uv run --locked --no-project --python $AutomationPython --script "$Pack\run.py" call debugpy_compare `
        --target-root $Target --reference-root $Reference --target-python $Python `
        --reference-python $Python --artifacts-root $Artifacts --arguments-file $argsFile
    if ($LASTEXITCODE -ne 0) { throw "Comparison failed: $name" }
}
```

Read each `comparison.json` as well as the two transcripts; an operation that
produces evidence can still report a difference or failed leg. In reattach, the
first DAP session disconnects with `terminateDebuggee: false`. The second
session must stop in the same live process before setting `done = True` in the
paused frame. Verify normal process exit and cleanup, not just `terminated`.

## Replay step and raised-exception stops

Use the same DAP client, the same saved `launch.py` bytes, and the same
interpreter for both pins. Run the following in a fresh launch session and a
fresh socket-attach session with each debugger. For launch, pass the program,
its directory as `cwd`, `console: "internalConsole"`, and `python` as
`[<same executable>, "-I", "-B"]`. For attach, start the owned interpreter with
`-I -B`, run the program after native listen and wait as above, and use the
published loopback endpoint for `attach.connect`.

1. Send `initialize` with one-based lines/columns and no reverse-terminal
   support. Send `launch` or `attach` with `justMyCode: true` and
   `subProcess: false`; wait for `initialized`.
2. Verify a source breakpoint at line 4, set `setExceptionBreakpoints` filters
   to `["raised"]`, and send `configurationDone`.
3. Expect the `breakpoint` stop at `compute:4` with `<module>:12` as caller.
   Read the top frame's `scopes` and `variables`: `number == 4`, `label == 'case'`.
4. Send `next` for the stopped thread. Expect `step` at `compute:5`, the same
   caller, and `result == 6` as an `int`. Continue.
5. Expect `exception` at `compute:7`, the same caller, and `result == 7` as an
   `int`. Request `exceptionInfo`: `ValueError`, `case:7`, break mode `always`.
   Compare the fixture frame headers in `details.stackTrace` separately from
   the live `stackTrace` request.
6. Continue. Verify stdout lines `caught case:7` and `result 7`, follow
   `exited(0)` then `terminated` in launch, and check `terminated` plus the
   owned process's actual zero exit in attach. Disconnect the launch client
   and join the owned process tree and DAP connection in both cases.

To isolate the exception-details difference, launch this fixture with only
the `raised` exception filter. Send `exceptionInfo` on the first stop, before
any stepping or frame evaluation, then `stackTrace` for the same thread.

```python
def raise_it():
    try:
        raise ValueError("case:7")
    except ValueError:
        print("handled", flush=True)


raise_it()
```

## Observed results on the original pins

| Case | Classification | Observations on the tested pins |
|---|---|---|
| Launch, breakpoint, locals, continue | Equivalent | Verified line 4; same stopped frame, values, stdout, exit 0 and DAP shutdown. |
| Native socket detach and reattach | Equivalent lifecycle; intentional wire and diagnostic differences | On both legs the same process stopped at lines 6 and 9 with `value` 7 and 12, survived the first disconnect, and printed `after reattach: 12` before exiting 0. debugpy2 additionally sent `continued` before `terminated` during detach; the [DAP protocol](https://microsoft.github.io/debug-adapter-protocol/specification#Events_Continued) does not require the redundant event when resumption is implied. Upstream also emitted its frozen-module warning on attach. |
| Launch and socket attach, `next` then caught exception | Equivalent stops, live stack, locals, and exit; confirmed exception-details mismatch | Both landed at lines 4, 5 and 7 with the same caller, locals, exception type/message and normal output. Both delivered `terminated` on attach without a DAP `exited`; the owned process exited 0. `exceptionInfo.details.stackTrace` omits the fixture caller on debugpy2. |
| Raised-only launch | Confirmed mismatch, [issue 348](https://github.com/microsoft/debugpy2/issues/348) | The live stack has `raise_it:3` and `<module>:8` on both pins. The debugpy2 exception details have only `raise_it:3`; upstream also has `<module>:8` and the trailing exception summary. Both printed `handled` and exited 0. |
| Forced tracing backends, other interpreters/platforms, editor and PID attach | Not run | Outside this initial matrix. |

During the caught exception stop, debugpy2's display text used
`builtins.ValueError`, while upstream used `ValueError`; the `exceptionInfo`
type and message agreed. Record the raw spelling, but compare the Python type
separately. Compare breakpoint IDs only against the registration in their own
session. Request IDs, process IDs, ports, and elapsed times are evidence, not
parity assertions. All completed pairs verified owned cleanup. Keep raw DAP
transcripts, debugger logs, loaded paths, and host process receipts private.

### Raised-only follow-up after the caller-frame fix

After [PR 357](https://github.com/microsoft/debugpy2/pull/357) fixed
[issue 348](https://github.com/microsoft/debugpy2/issues/348), only the
raised-only launch case was rerun. The debugpy2 pin was
`2da3f0eea0aecf1835247dd44d856dca8ae2fa0b`; the reference pin, interpreter,
default backends and fixture stayed the same. To replay this follow-up, use
that debugpy2 pin with the raised-only recipe above.

Both `exceptionInfo.details.stackTrace` responses include `<module>:8` and
`raise_it:3`. debugpy2 lists the caller first; upstream lists the raising
frame first and appends a final `ValueError: case:7` line that debugpy2 omits.
Both report the same live stack and exception type/message, print `handled`,
and exit 0. Owned cleanup was verified for both. No other case was rerun.
