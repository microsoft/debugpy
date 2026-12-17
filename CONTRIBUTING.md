# Contributing to `debugpy` v2

[![CI](https://github.com/microsoft/debugpy2/actions/workflows/ci.yml/badge.svg)](https://github.com/microsoft/debugpy2/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-brightgreen.svg)](LICENSE)

This guide describes development in `microsoft/debugpy2`. For an introduction to
the debugger, repository layout, and architecture, see the
[onboarding guide](docs/onboarding.md), [CONTEXT.md](CONTEXT.md), and
[architecture decisions](docs/adr/README.md).

## Contributing a pull request

This project welcomes contributions and suggestions. Most contributions require you to agree to a
Contributor License Agreement (CLA) declaring that you have the right to, and actually do, grant us
the rights to use your contribution. For details, visit https://cla.microsoft.com.

When you submit a pull request, a CLA-bot will automatically determine whether you need to provide
a CLA and decorate the PR appropriately (e.g., label, comment). Simply follow the instructions
provided by the bot. You will only need to do this once across all repos using our CLA.

## Development tools

You need Git and at least one supported Python interpreter. The package requires
**Python 3.10 or later**, as declared in [setup.py](setup.py); the current
[tox matrix](tox.ini) covers Python **3.10 through 3.15**. You do not need every
version installed to work on one test environment.

Use a virtual environment for the editable checkout and development tools.
Run the commands below from the repository root. These examples use Python 3.12;
substitute another installed, supported version as needed.

On Windows (PowerShell):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On Linux or macOS:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
```

With that environment activated, install the checkout and tools:

```text
python -m pip install -e .
python -m pip install ruff tox import-linter
```

We use [Ruff](https://docs.astral.sh/ruff/) for linting and formatting,
[tox](https://tox.wiki/) for isolated test environments, and
[import-linter](https://import-linter.readthedocs.io/) for package-layer
boundaries. Tox installs test dependencies into its own environments. For direct
pytest runs, install the requirements described below.

A source installation on CPython builds the small native interruption helper
used by `onTerminate: "KeyboardInterrupt"`. Install a C compiler and Python
development headers before `pip install -e .` (MSVC Build Tools on Windows,
Xcode Command Line Tools on macOS, or the system compiler and Python development
package on Linux). After editing its C source, rebuild with
`python setup.py build_ext --inplace`. Native builds are specific to the Python
version and ABI, including free-threaded builds.

Prebuilt native attach-to-PID libraries are checked in; rebuilding them also
requires a C toolchain. Attach-to-PID tests need `gdb` on Linux or
`lldb` on macOS, and permission to inspect the target process. See the
[PID-injection architecture decision](docs/adr/0002-pid-injection.md).

We recommend [Visual Studio Code](https://code.visualstudio.com/) with the
[Python extension](https://marketplace.visualstudio.com/items?itemName=ms-python.python)
and [Python Debugger extension](https://marketplace.visualstudio.com/items?itemName=ms-python.debugpy),
but an editor is not required to run the tools or tests.

For the pinned side-by-side DAP cases and replay instructions, see
[Windows DAP behavior parity](docs/windows-dap-parity.md).

## Linting

From the repository root, run the Ruff check used by
[GitHub CI](.github/workflows/ci.yml):

```text
python -m ruff check .
```

The [Azure pipeline](azure-pipelines/pipelines.yaml) also checks package-layer
boundaries. With the editable checkout installed, run:

```text
lint-imports
```

Ruff settings and import contracts are in [pyproject.toml](pyproject.toml).

## Formatting

Use Ruff to format Python files you add or edit. For example, after editing
`src/debugpy/server/cli.py`:

```text
python -m ruff format src/debugpy/server/cli.py
```

The configured line length is 88. Keep formatting scoped to changed files rather
than reformatting unrelated code.

## Running tests

### With tox

Tox builds and installs the package, installs
[tests/requirements.txt](tests/requirements.txt), and runs pytest in an isolated
environment. Choose an environment for a Python version you have installed:

```text
python -m tox -e py312
```

The standard environments in [tox.ini](tox.ini) are `py310`, `py311`,
`py312`, `py313`, `py314`, and `py315`, each with a `-cov` variant. Running
`python -m tox` without `-e` selects the whole default matrix, including coverage
variants, and requires all those interpreters.

Pass pytest arguments after `--` to focus a run:

```text
python -m tox -e py312 -- tests/debugpy/test_breakpoints.py -k conditional
```

Use `--develop` for an editable installation when iterating, then run without it
to check the packaged installation before submitting code:

```text
python -m tox -e py312 --develop -- tests/debugpy/test_breakpoints.py
python -m tox -e py312 -- tests/debugpy/test_breakpoints.py
```

Other useful selections include multiple interpreters and coverage:

```text
python -m tox -e py310,py312
python -m tox -e py312-cov -- tests/tests/
```

The DAP integration scenarios are under `tests/debugpy/`, with shared harness
code in `tests/debug/`. Focused internal tests are under `tests/tests/`.
[pytest.ini](pytest.ini) sets a 90-second per-test timeout and deselects tests
marked `manual` by default. Test logging options include `--debugpy-log-dir` and
`--debugpy-log-passed`.

The [CI workflow](.github/workflows/ci.yml) runs smoke-test groups; the
[full test workflow](.github/workflows/full-tests.yml) defines the broader
platform/version matrix. These workflows use explicit test-file lists rather
than discovering every test automatically. When adding a test file, add it to
the appropriate group in all applicable `full-tests*.yml` workflows, and
consider whether it belongs in a smoke-test group in `ci.yml`. Leave a file out
only when there is a deliberate reason, such as a platform-specific test.

The full test matrix runs all test groups on native Linux ARM64
(`ubuntu-24.04-arm`), including the free-threaded Python lanes. The ARMv7
helper check under QEMU in the native attach workflow is separate: it does not
run the full debugger suite or validate an ARMv7 wheel.

### CI wheel builds

The [native attach workflow](.github/workflows/attach_to_process.yml) builds and
verifies non-release wheels. To run it against a pushed branch without opening
a pull request, use `gh workflow run attach_to_process.yml --ref <branch>`.
Download the `wheel-<tag>` artifacts from the run; `injection-distributions`
contains the full source distribution. Build jobs upload candidate wheels before
validation; an artifact's presence alone does not mean it is validated. A wheel
counts as validated only after all matching `install-<tag>-<arch>` jobs pass their
installed-wheel and native PID attach checks. The universal2 archive requires
both macOS jobs (native ARM64 and native Intel) to pass against that same archive.

| CI runner | Architecture | CPython ABI | Wheel platform tag |
|---|---|---|---|
| Windows | x64, x86 (WOW64), ARM64 | `cp313-cp313` | `win_amd64`, `win32`, `win_arm64` |
| Ubuntu 24.04 | x86_64, aarch64 | `cp313-cp313` | `linux_x86_64`, `linux_aarch64` |
| macOS 15 | ARM64 and Intel (one universal2 archive) | `cp314-cp314` | `macosx_15_0_universal2` |

These are interpreter-specific builds, not `abi3` or release compatibility
claims. Linux wheels use runner-native tags: they are not audited as manylinux
or musllinux wheels. Linux i686 and ARM32 helpers are still built and checked,
but their wheel installs and PID attach are not part of this matrix. Other
Python minors, free-threaded or non-CPython builds, thin macOS wheels, and Rosetta
installs are not wheel CI targets.

Six build cells upload wheels for seven dependent native install checks. macOS
builds one genuine universal2 wheel with both compiler/linker architecture flags
and verifies the extension's ARM64 and x86_64 slices with `lipo`. Both native
macOS runners download and install that same archive, without retagging or Rosetta.
Each install cell validates the archive and installs that exact wheel in a fresh
matching environment to exercise the native extension, adapter startup, and native
PID attach. Windows and Linux test the pre-3.14 fallback; macOS tests the existing
noninteractive sudo/LLDB recovery path. Windows x64 and ARM64 wheels also retain
the x86 DLL for the injector's 32-bit target selection. CI checks the installed
selection and tests the x86 DLL in the x86 cell; it does not claim that a
cross-bitness PID session passed. This workflow does not sign or publish wheels.

#### Portable wheel

To build the opt-in `py3-none-any` wheel, install `build` in your development
environment, then run from the repository root:

```bash
DEBUGPY_BUILD_PORTABLE=1 python -m build --wheel
```

On Windows PowerShell:

```powershell
$env:DEBUGPY_BUILD_PORTABLE = '1'
python -m build --wheel
Remove-Item Env:DEBUGPY_BUILD_PORTABLE
```

No C compiler is needed. The portable wheel supports launch and socket attach
on Python 3.10+ and PID attach via `sys.remote_exec` on compatible CPython 3.14+
interpreters. It cannot use native PID attach or fallback, or
`onTerminate: "KeyboardInterrupt"`. On free-threaded CPython without
`_live_code`, breakpoint tracing uses the existing global fallback.

`ci.yml` builds one portable wheel and smoke-tests that exact artifact on Linux
x64 (3.10 launch and 3.14 PID attach) and Windows x64 (3.14 PID attach through a
venv launcher PID). These CI artifacts are not published releases.

### Performance comparisons

The [neutral performance comparison guide](docs/performance-comparison.md)
describes the standalone Windows benchmark driver, pinned upstream baseline,
correctness gates, raw reports, and optional statistical checks. The manual
**Performance comparison** workflow runs it separately from ordinary PR tests;
shared-runner timing is not a default PR gate.

### Testing both tracing engines

Python 3.12 and later normally use `sys.monitoring`; Python 3.10 through 3.11 use
`sys.settrace`. For changes to tracing, stepping, or exceptions, exercise relevant
tests with both engines. In addition to using an older interpreter, you can
force settrace on Python 3.12+ with `DEBUGPY_USE_SETTRACE=1`, which tox passes
through to its test environment.

On Windows (PowerShell):

```powershell
$env:DEBUGPY_USE_SETTRACE = "1"
python -m tox -e py312 --develop -- tests\debugpy\test_breakpoints.py
Remove-Item Env:\DEBUGPY_USE_SETTRACE
```

On Linux or macOS:

```bash
DEBUGPY_USE_SETTRACE=1 python -m tox -e py312 --develop -- tests/debugpy/test_breakpoints.py
```

### Running tests without tox

After the editable installation above, install the test requirements for your
interpreter. For a free-threaded interpreter, use
[tests/requirements-base.txt](tests/requirements-base.txt) instead of
`tests/requirements.txt`: gevent is not available on free-threaded Python, so its
tests skip. Use direct pytest on those builds, as the full CI workflows do,
rather than the standard tox environment IDs.

For a standard Python build, install the full requirements and invoke pytest
from the repository root:

```text
python -m pip install -r tests/requirements.txt
python -Xfrozen_modules=off -m pytest tests/debugpy/test_breakpoints.py
```

Keep `-Xfrozen_modules=off` when running pytest directly, matching tox's test
command so frozen standard-library modules can be traced.

## Using modified debugpy in Visual Studio Code

The Python Debugger extension uses debug type `"debugpy"`. To use this checkout
instead of the bundled debugger, set `"debugAdapterPath"` in `.vscode/launch.json`
to the checkout's **`src/debugpy/adapter` directory**, not the package root.

For a VS Code workspace opened at this repository's root:

```json
{
    "version": "0.2.0",
    "configurations": [
        {
            "name": "Python: Current file (local debugpy)",
            "type": "debugpy",
            "request": "launch",
            "program": "${file}",
            "console": "integratedTerminal",
            "debugAdapterPath": "${workspaceFolder}/src/debugpy/adapter"
        }
    ]
}
```

If your workspace is a different project, replace the adapter path with the
absolute path to `src/debugpy/adapter` in this checkout. Select a supported Python
interpreter in VS Code before starting the debug session.
