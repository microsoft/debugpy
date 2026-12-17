# MAI findings

## microsoft/debugpy2#397: Allow a debug server to declare its source root independently of cwd

Tools used to investigate and verify the fix:

- `github-mcp-server-issue_read`: Read the issue and its acceptance criteria.
- `functions.glob`: Located repository guidance and relevant tests.
- `functions.rg`: Searched for `pathMappings`, `path_mapping`, `remoteRoot`,
  `localRoot`, and related configuration handling.
- `functions.view`: Read the public API, server configuration, DAP adapter,
  path mapper, test harness, and repository guidance.
- `functions.powershell`: Ran Git commands to inspect and sync the branch;
  ran Ruff, import-linter, pytest, and tox; and inspected validation failures.
- `functions.apply_patch`: Added and edited the implementation, documentation,
  and regression tests.
- `functions.read_powershell`: Retrieved output from longer-running validation
  commands.

The key finding was in `src/debugpy/common/json.py`: `json.array()` converts
an omitted property to `[]`. The server therefore checks whether the client
actually supplied `pathMappings`, so omission uses the server default while an
explicit `[]` disables it.

The original issue also identified VS Code's default `remoteRoot: "."`.
The server can declare `remoteRoot` independently through `debugpy.configure`,
the CLI, or `DEBUGPY_REMOTE_ROOT` / `PYDEVD_REMOTE_ROOT`. This replaces `"."`
without overriding explicit client paths or an empty list.

Validation included passing Python 3.13 tests for both tracing backends and a
packaged install. Ruff passed on the changed files, and import-linter passed all
three package contracts. Repository-wide Ruff reported an unrelated existing
error in `tests/tests/test_source_references.py`.

## MAI-specific guidance: prefer the smallest useful output

Other models may not need this guidance. For MAI, start with the smallest
output that answers the current question; fetch details only when a specific
question remains unanswered.

- For PR status, request only the head SHA, base branch, state, and a summary
  of checks grouped by workflow. A full `gh pr checks` matrix can add tens of
  kilobytes without answering anything beyond that summary.
- For pytest failures, start with `-q --tb=short --show-capture=no`. Read the
  relevant captured log or traceback only if the short failure is insufficient.
- For Git inspection, prefer targeted status, branch, or diff summaries over
  dumping all branches or full diffs when only a specific fact is needed.

### Ruff formatting

- Do not blindly run `ruff format` on a whole changed file: existing formatting
  drift can produce unrelated edits that then have to be reviewed and undone.
- Preview with `ruff format --diff <file>`. For a pre-existing unformatted file,
  use `ruff format --range=START-END <file>` on the changed lines (one file at
  a time), or format manually. Whole-file formatting is appropriate when the
  baseline is already clean or a whole-file change is explicitly requested.
- Keep `ruff check` separate: it is linting, not a formatting check.
