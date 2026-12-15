# Troubleshooting

If you're having trouble with debugpy, check below for information which may help. If something isn't covered here, please file an issue with the information given in [Filing an issue](#filing-an-issue).

## Known Issues

There are a few known issues in the current version of the debugger:

### Breakpoints not set
If you receive an error saying **breakpoint not set**, then look at your path mappings in `launch.json`. See Meta-Issue [#2976](https://github.com/Microsoft/vscode-python/issues/2976) for more details. 

### Debugging Library Files
If you want to debug library files, you have to disable `justMyCode` in `launch.json`. Previously this setting was `debugStdLib`. For example:
```js
{
    "name": "Terminal",
    "type": "python",
    "request": "launch",
    "pythonPath": "${config:python.pythonPath}",
    "program": "${file}",
    "console": "integratedTerminal",
    "justMyCode": false
},
```

## PID Attach and Disabled Remote Debugging

CPython's `-X disable-remote-debug` and `PYTHON_DISABLE_REMOTE_DEBUG=1` disable
its remote-execution mechanism in the interpreter started with those controls.
The attaching interpreter and target may have different settings. debugpy's
policy is mechanism-specific: **native fallback remains permitted**, subject to
the same OS permissions, target checks, tools, and native binaries as other
native attachment.

| Diagnostic | Meaning and next action |
| --- | --- |
| Disabled in the calling interpreter | Caller runtime configuration prevented remote scheduling; target configuration is unknown. Native is selected without a fresh remote retry in a helper. |
| Disabled in the target interpreter | CPython observed the target's effective disabled state. The report does not distinguish a runtime opt-out from compiled-out support. Native is selected. |
| API unavailable or support not compiled in | Not evidence of an explicit runtime opt-out. Older supported interpreters retain native attach. |
| Permission, compatibility, or runtime lookup failure | Not an opt-out diagnosis. Existing fallback/elevation handling remains; retain the original error when troubleshooting. |

To select native directly, set `DEBUGPY_USE_INJECTION=1` in the environment of
the attaching CLI or adapter before starting it. This skips remote execution;
it does not change the target's CPython controls, confer privileges, or bypass
authentication. The override is **not required** for fallback under this policy.
On Linux, native PID attach uses `gdb` by default; pass
`--linux-attach-prefer-lldb` on the CLI (or `DEBUGPY_EXTRA_ARGV`), or set
`"linuxAttachPreferLldb": true` in a DAP `attach` request, to prefer `lldb`
with Python scripting support (`python3-lldb`). If `lldb` is not found on
`PATH`, debugpy logs a diagnostic and falls back to `gdb`; on Python 3.14+
without `DEBUGPY_USE_INJECTION=1`, `sys.remote_exec` remains the primary
mechanism regardless of `--linux-attach-prefer-lldb`.

Scheduling success is not proof of attachment. A finite-budget request can withdraw
an **unadmitted** remote candidate and dispatch native once, but only through the
shared pre-import gate and with the original process instance verified. After a
grant is consumed, a bootstrap error, missing feedback, or connection timeout never
starts another initialization. A
dispatched terminal helper with unknown scheduling outcome is not proof of a
failed schedule either. `DEBUGPY_PROCESS_SPAWN_TIMEOUT` covers the entire request,
including elevation; zero disables recovery and retains an indefinite gated
handshake wait. Admitted/partial state may require restarting the target.
[The PID-attach documentation](README.md#cpython-remote-debugging-controls-and-native-fallback)
describes the policy and its relationship to the existing connection handshake.

## Filing an issue

When filing an issue, make sure you do the following:

- Check existing issues for the same problem (also see the "Known Issues" section above for widespread problems).
- Follow instructions in [this](https://github.com/microsoft/debugpy/blob/main/.github/ISSUE_TEMPLATE/bug_report.md) template for filing a bug report.
- Include any debugger logs that you may have. See [here](https://github.com/microsoft/debugpy#debugger-logging) for instructions on how to enable logging.
