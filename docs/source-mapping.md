# Generated-source mapping

debugpy2 supports the **custom** `setSourceMap` request. It is not a standard DAP
request, a launch option, or an automatically discovered source map. Clients and
integrations must explicitly send it after the launch/attach `initialized` event,
during configuration or while the session is running. Existing editor and
notebook clients are not automatically updated by this feature.

```json
{
    "command": "setSourceMap",
    "arguments": {
        "source": {"path": "C:\\project\\generated_demo.py"},
        "sourceMaps": [
            {
                "line": 2,
                "endLine": 4,
                "runtimeSource": {"path": "<generated-cell-1>"},
                "runtimeLine": 1
            }
        ]
    }
}
```

Each entry maps an inclusive editor range to an equally sized runtime range:
`runtimeLine + (editorLine - line)`. In this example, editor lines 2-4 map to
runtime lines 1-3. Reverse translation uses the same offset. One editor source
can map to several runtime sources, or to disjoint ranges in one runtime source.
Unmapped locations retain their ordinary source and line behavior.

Editor `source.path` is translated through ordinary `pathMappings` toward the
debuggee first, then through the generated-source mapping. `runtimeSource.path`
is already in debuggee coordinates; it must match the generated code's filename.
Synthetic names such as `<generated-cell-1>` do not require a physical file.
Mapped stack frames and breakpoint locations are translated back before ordinary
debuggee-to-client path presentation.

Every request replaces the complete mapping set for its editor source. An empty
`sourceMaps` array clears it. Successful responses have no required body. Existing
breakpoints are rebound using their original requested editor lines, retaining
their IDs, conditions, log messages and hit counts. Removed runtime destinations
are retired too. Ordinary DAP `breakpoint` events with `reason: "changed"` report
rebinding and verification/location changes.

All paths must be nonempty strings without null characters. All three line
fields must be positive integers, not booleans; `endLine` must be at least `line`.
Editor ranges cannot overlap, and runtime ranges for the same runtime source
cannot overlap (including shared endpoints). Different editor sources cannot
claim the same runtime source, even with disjoint ranges. Missing properties,
malformed entries and conflicting ranges are request errors. Validation is
atomic: a rejected request leaves the previous mapping and breakpoints intact.

Mappings are session-local and are discarded on disconnect, termination or
session reset. The same mapping service is used by monitoring and settrace.
Mapped ranges identify Python locations directly; clients remain responsible for
choosing executable lines. Ordinary breakpoint adjustment still applies outside
mapped editor ranges. Mapped synthetic frames participate in normal stepping.
Step-in targets use editor line numbers. Goto translates its editor target to a
runtime location, but retains Python's same-code-block and valid-jump restrictions.
This is line-only mapping: mapped frames use column 1, and generated column
positions are not presented as editor columns.

For example, save this as `generated_demo.py`:

```python
# generated_demo.py
cell = """value = 40
value += 2
print(value)
"""

exec(compile(cell, "<generated-cell-1>", "exec"))
```

Use `justMyCode: false`, install the mapping above, then set a breakpoint on editor
line 3. It stops before runtime line 2, reports editor line 3, and exposes
`value == 40`. Continuing prints `42`.

There is no `setPydevdSourceMap` or `pydevdSourceMaps` compatibility alias, pydevd
dependency, automatic map generation, or general source-text retrieval extension.
