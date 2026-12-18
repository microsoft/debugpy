# Fix #494: Retry Django's autoreloader module scan in the Django test app

**Status (2026-12-17): Ready for PR.** Implementation, local validation and direct review are complete. Archival, publication, PR CI, the source PR Watcher handoff, merge, and the #494 closure decision are pending.

## Context

- Source: [microsoft/debugpy2 #494](https://github.com/microsoft/debugpy2/issues/494), a CI flake. The issue is assigned to heejaechang. PR: not yet published.
- Base: `7eb128da8203c72b858b6e61aa14ddb38a71774d` (origin/main, "Support local debugger attachment without TCP (#578)"). Branch: `heejaechang-django-autoreloader-ci-flake`.
- Goal: Stop `tests/debugpy/test_django.py::test_django_breakpoint_multiproc` from failing on free-threaded CI cells when Django's autoreloader raises a transient `KeyError`.
- Non-goals: This change is a mitigation for debugpy2 CI only. It is not an upstream Django fix. It does not change debugger runtime behavior.
- User impact: Debugger users see no runtime change. The expected benefit is more reliable free-threaded CI.
- Authority: The user accepted the fixture-only workaround, labeled A1, through the coordinator session. The user authorized one debugpy2 PR with a non-closing issue reference (`Relates to #494`). The PR goes through the source publication path, with one source PR Watcher. Merge, #494 closure and an upstream Django report are not authorized.
- Terms used in this plan:
  - Free-threaded build: a CPython build without the GIL (global interpreter lock). Its version has a `t` suffix, such as `3.15.3t`. A GIL build is a default build with the lock.
  - Cell: one CI matrix entry, such as `windows-11-arm py3.14t`.
  - Backend: debugpy's tracing backend. "monitoring" uses `sys.monitoring`. "settrace" uses `sys.settrace`.
  - Start mode: how the test starts the debug session. This plan covers `launch` and `attach_connect(cli)`.
  - `RUN_MAIN` child: the child process in which Django's autoreloader runs the server.
  - StatReloader: Django's polling file watcher. On each tick, it scans the loaded modules for files to watch.
  - BackChannel: the harness connection that the test app uses to send messages to the test.
  - RCA: root-cause analysis.
  - DAP: Debug Adapter Protocol.
  - WSL: Windows Subsystem for Linux.

## Constraints & policies

- Only `tests/test_data/django1/app.py` changes (+20 lines). There are no debugpy runtime, harness or timeout changes.
- Use a non-closing issue reference. The coordinator decides closure after merge and relevant free-threaded CI evidence.
- CI reruns: Rerun only for transient or unrelated failures. Use only normal reruns of the same PR head commit. Do not start duplicate reruns. Do not use scratch refs or scratch workflows. Do not start experimental runs. Do not bypass checks.
- #426 and #518 own the startup and attach code paths. This change does not touch them.
- Local runs used a shared host. Tests ran sequentially. Cleanup used only owned process handles.

## Acceptance Contract

1. **Observable change**: When importlib briefly removes a module from `sys.modules` during the Django test app's autoreloader scan, the scan retries with a fresh snapshot of `sys.modules`. The server child does not die. `test_django_breakpoint_multiproc` does not time out on this race.
2. **Success criteria**:
   - [x] Under the forced race, the test fails with the original fixture and passes with the fixed fixture. The six forced pairs cover both backends, both start modes, and Python 3.15.3t, 3.14.11t and 3.14.6t.
   - [x] All unforced selections pass, including whole-file runs and `test_django_breakpoint_multiproc` runs. One settrace whole-file run deselected 2 unrelated template-exception variants.
   - [x] `ruff check` and `ruff format --check` pass on `tests/test_data/django1/app.py`.
3. **Regression guard**:
   - [x] A persistent `KeyError` still fails visibly. The wrapper makes one final call without a `KeyError` handler.
   - [x] No debugpy runtime code changes.
   - [x] `--noreload` tests do not call the wrapper.
4. **Scope boundary**: The test fixture only. This change is not an upstream Django fix. There is no debugpy runtime, harness or timeout change.

## Strategy

1. Use CI evidence and a no-debugger reproduction to locate the race. Then force the exact interleaving, meaning the order of the racing statements, in the real harness.
2. Wrap Django's `autoreload.iter_all_python_module_files` in the test app. Retry on `KeyError` with a fresh snapshot.
3. Prove the forced race before and after on both backends and both start modes. Run unforced selections, lint and a direct review.
4. Archive this plan, publish one PR, and hand off to the source PR Watcher. The coordinator decides closure after merge.

## Work items

| Work item | Status | Owner | Exit criteria |
| --- | --- | --- | --- |
| Confirm issue scope, ownership and acceptance | Done | DebugpyFix | #494 is assigned to heejaechang. The scope is the Django test fixture only. #426 and #518 keep the startup and attach code paths. The acceptance contract is recorded. |
| Reproduce and verify root cause (RCA gate PASS, adversary SURVIVED) | Done | DebugpyFix | The CI scan, a no-debugger reproduction and the forced interleaving show the race between Django's module scan and CPython's import. The RCA gate passes. The cause survives the RCA adversary review. The open question about the tail of the race window is recorded. |
| Implement fixture mitigation (A1) | Done | DebugpyFix | Only `tests/test_data/django1/app.py` changes (+20 lines). The wrapper retries up to 3 times on `KeyError`, then makes one final unguarded call. No debugpy runtime, harness or timeout code changes. |
| Verify forced before/after and unforced runs | Done | DebugpyFix | All 6 forced pairs fail with the original fixture and pass with A1. All unforced selections pass. No unforced run logs a `KeyError`. |
| Review and lint | Done | DebugpyFix | Direct review finds no actionable finding. ruff 0.17.7 `ruff check` and `ruff format --check` pass on the changed file. |
| Archive plan and publish one PR (`Relates to #494`) | Pending | Caller (source publication) | The caller archives this plan under `.github/plans/archived/`. The caller publishes one PR with `Relates to #494` through the source publication path. The archived plan path and the PR URL are recorded. |
| Verify PR CI | Pending | Source PR Watcher | Required check outcomes on the published PR head are recorded. Any rerun is a normal same-head rerun for a transient or unrelated failure. |
| Hand off source PR Watcher | Pending | Caller | One source PR Watcher is attached to the published PR. Its state is recorded. |
| Merge | Pending | Human / coordinator | A human or the coordinator decides merge as a separate, explicit action. The merge disposition is recorded. |
| #494 closure decision | Pending | Coordinator | The coordinator decides closure after merge and passing free-threaded integration CI evidence. The decision is recorded. If the `KeyError` recurs after closure, the coordinator reopens #494. |

## Investigation log

The caller supplied the results below. The planner did not rerun any check. Private evidence is under the session artifact key `issue-494`.

### CI evidence (read-only scan, 2026-11-17 to 2026-12-17)

- The scan covered 432 workflow runs and 18,174 `integration` jobs. It read all 109 failed integration job logs.
- A signature hit is a failed job with the call chain `autoreload.py:689 -> 678 -> 361 -> 367 -> 407 -> 428 -> 320 -> 118 -> 120`, then a `KeyError`, then the BackChannel timeout in `test_django_breakpoint_multiproc`.
- The scan found 6 signature hits. All 6 are on free-threaded builds. That is about 0.14% of 4,314 finished free-threaded integration jobs. GIL builds had 0 hits in 13,484 integration jobs.
- The hits are on unrelated branches by two authors. So no single PR causes them.

| CI job | Date | Cell | Start mode | Missing key | Note |
| --- | --- | --- | --- | --- | --- |
| [job 154389878059](https://github.com/microsoft/debugpy2/actions/runs/50077748655/job/154389878059) | 2026-12-17 | ubuntu-24.04-arm py3.14t (3.14.11) | `attach_connect(cli)` | `django.views.csrf` | On the #571 branch |
| [job 150575177078](https://github.com/microsoft/debugpy2/actions/runs/48956325643/job/150575177078) | 2026-12-12 | ubuntu-latest py3.15t | `launch` | `django.utils.cache` | The original #494 report |
| [job 147048970288](https://github.com/microsoft/debugpy2/actions/runs/47939504192/job/147048970288) | 2026-12-07 | windows-11-arm py3.14t | `attach_connect(cli)` | `django.db.migrations.operations.base` | |
| [job 146552521787](https://github.com/microsoft/debugpy2/actions/runs/47796806231/job/146552521787) | 2026-12-07 | windows-11-arm py3.14t | `launch` | `django.db.migrations.operations.base` | |
| [job 144125066837](https://github.com/microsoft/debugpy2/actions/runs/47069522614/job/144125066837) | 2026-12-03 | windows-11-arm py3.15t | `attach_connect(cli)` | `django.views.defaults` | |
| [job 138333517056](https://github.com/microsoft/debugpy2/actions/runs/45361815752/job/138333517056) | 2026-11-24 | windows-latest py3.14t | `launch` | `django.views.defaults` | |

- macOS had 0 hits in 1,058 finished free-threaded jobs. At the observed rate, about 1.5 hits were expected. So 0 hits do not show that macOS is unaffected.

### Root cause

- In Django 6.1.4, `iter_all_python_module_files` in `django/utils/autoreload.py` (lines 117-122) is not atomic. Line 117 runs `keys = sorted(sys.modules)`. Then a generator at line 120 looks up each key with `map(sys.modules.__getitem__, keys)`.
- CPython's `importlib._bootstrap._load_unlocked` pops each new module from `sys.modules` and reinserts it at the end of every import. This code is at lines 873-874 in 3.15.3t, lines 954-955 in 3.14.11, and lines 949-950 in 3.14.6t.
- On free-threaded builds, two threads overlap. `django-main-thread` imports modules during the `runserver` startup system checks. At the same time, the StatReloader tick on MainThread runs the scan. A lookup can land between the pop and the reinsert. That lookup raises `KeyError`.
- The uncaught `KeyError` kills the `RUN_MAIN` server child before `on_bind` sends the BackChannel message. The harness then fails with `RuntimeError: BackChannel[1] was not established within 60s` (`tests/debug/comms.py:248`).
- A longer timeout cannot help. In the original CI failure, the debuggee process tree had already exited with code 1 about 1 s into the session.
- debugpy does not produce the race:
  - With no debugger on 3.15.3t, a stress run called Django's unmodified function during concurrent imports. It raised 24 `KeyError`s. Every one was on a key that was still being imported. Stable keys had 0 misses in about 10.5 million lookups.
  - An instrumented run placed 95 of 95 `KeyError`s inside that key's window between the pop and the reinsert.
  - A control reader that used `sys.modules.copy()` had 0 errors. A run with `PYTHON_GIL=1`, which turns the GIL on, had 0 `KeyError`s in 20 s.
  - With the monitoring backend, debugpy enables no events on `_load_unlocked` (0 of 385 imports). The median and p99 (99th percentile) race windows match a no-debugger calibration.
  - Not verified: whether debugpy widens the tail of the window, meaning its longest cases. The maximum monitoring gap was 71.4 µs. The calibration maximum was 4.9 µs. Under settrace, the reader window is about 25 times longer than under monitoring.
- RCA gate: PASS. RCA adversary: SURVIVED, so the adversary review did not disprove the cause.

### Upstream status

- Django 6.1.4 and Django main still have this code. Django stable/4.2.x, stable/5.2.x and stable/6.0.x have the same function.
- No ticket in Django Trac, Django's issue tracker, reports this `KeyError`. Trac ticket 31372 (Django 2.2, "dictionary changed size during iteration") is related. Django closed it because Django 3.0 had already changed the code, not as a refusal.
- CPython main still pops and reinserts the module.

### Implemented change (A1)

The change is in `tests/test_data/django1/app.py` (+20 lines):

- It adds `from django.utils import autoreload` (line 15).
- It saves the original function as `original_iter_all_python_module_files = autoreload.iter_all_python_module_files`.
- It defines a wrapper, `iter_all_python_module_files()`. The wrapper calls the original up to 3 times and catches `KeyError` each time. If all 3 calls raise `KeyError`, it makes one final unguarded call, which has no `KeyError` handler. So a persistent `KeyError` still fails visibly.
- Each call to the original sorts `sys.modules` again. So each retry takes a fresh snapshot.
- It installs the wrapper with `autoreload.iter_all_python_module_files = iter_all_python_module_files`.
- A code comment explains the race.

Django looks up this name as a module global at call time, in `watched_files` (`django/utils/autoreload.py:320`). So the patch takes effect. That line is the only caller of the function. `--noreload` tests never call the wrapper. `test_django_breakpoint_multiproc` is the only reloader-mode test.

### Forced before/after proof

- Method: A private probe forces only the order of the real statements. First, the reader sorts `sys.modules` while the target key is present. Next, the importer runs the real `sys.modules.pop`. Then the reader looks up the key. The importer reinserts the key 2 s later. The probe does not modify Django or importlib.
- Each row runs the same forced scenario twice: once with the original `app.py` ("Original") and once with A1 ("Fixed"). All runs used the repository's own pytest DAP harness.

| Host | Python (GIL off) | Start mode | Forced key | Backend | Original | Fixed |
| --- | --- | --- | --- | --- | --- | --- |
| WSL x64 | 3.15.3t | `attach_connect(cli)` | `django.views.csrf` | monitoring | FAIL 64.3 s | PASS 6.2 s |
| WSL x64 | 3.15.3t | `attach_connect(cli)` | `django.utils.cache` | monitoring | FAIL 63.5 s | PASS 4.8 s |
| WSL x64 | 3.15.3t | `launch` | `django.views.csrf` | monitoring | FAIL 62.4 s | PASS 6.7 s |
| WSL x64 | 3.15.3t | `launch` | `django.utils.cache` | settrace | FAIL 64.8 s | PASS 29.4 s |
| WSL x64 | 3.14.11t | `attach_connect(cli)` | `django.views.csrf` | monitoring | FAIL 63.3 s | PASS 5.8 s |
| Windows x64 | 3.14.6t | `attach_connect(cli)` | `django.views.csrf` | settrace | FAIL 75.9 s | PASS 70.4 s |

- The WSL rows ran on base `b7c9855`. The fixture, the Django test file and the test harness (`tests/debug`, `tests/conftest.py`, `tests/pytest_fixtures.py`) are identical between `b7c9855` and the final base `7eb128d`. The Windows row ran on `7eb128d`.
- Every original run logged `KeyError: '<forced key>'` from `autoreload.py:120`, then the BackChannel timeout. The Windows original run had the same traceback chain as CI.
- The 3.14.11t row matches the #571 variant (same start mode and key). With the fixed fixture, the probe recorded these calls of the real Django function: `ok` at 13.7 ms, `KeyError` at 1054.7 ms, `ok` at 1059.5 ms, and `ok` at 2100.9 ms. The importer reinserted the module at 3055.4 ms. So the retry succeeded while the key was still missing. It succeeded because the fresh snapshot did not contain the key.
- In the Windows fixed run, the probe recorded the `KeyError` 4 ms after the pop. The retry took a fresh snapshot of 651 keys, and the server bound. Limit: the probe's own JSON write delayed that retry until after the reinsertion. So this row shows recovery, but not a retry while the key was missing.
- A first Windows attempt was not valid. Both variants passed, because the probe's own JSON write blocked the reader for 3.19 s (original) and 2.75 s (fixed). Both waits are past the 2 s window. That one probe write was removed from both variants, and the pair was run again. The table shows the rerun.

### Unforced validation of the fixed fixture

A bracketed selection is the pytest parameter ID for the start mode.

| Host | Python | Backend | Selection | Result |
| --- | --- | --- | --- | --- |
| WSL x64 | 3.15.3t | monitoring | `[attach_connect(cli)]` | 5/5 PASS |
| WSL x64 | 3.15.3t | monitoring | `[launch]` | 5/5 PASS |
| WSL x64 | 3.15.3t | monitoring | whole `test_django.py` | 34/34 PASS |
| WSL x64 | 3.15.3t | settrace | whole file, 2 template-exception variants deselected | 32 passed, 2 deselected |
| WSL x64 | 3.14.11t | monitoring | whole `test_django.py` | 34/34 PASS (74.4 s) |
| WSL x64 | 3.14.11t | monitoring | `[attach_connect(cli)]` | 3/3 PASS |
| WSL x64 | 3.14.11t | monitoring | `[launch]` | 3/3 PASS |
| Windows x64 | 3.14.6t | settrace | `test_django_breakpoint_multiproc` | 2/2 PASS (59.2 s) |
| Windows x64 | 3.14.4 (GIL on) | monitoring | `test_django_breakpoint_multiproc` | 2/2 PASS (30.1 s) |
| Windows x64 | 3.14.4 (GIL on) | monitoring | whole `test_django.py` | 34/34 PASS (240.1 s) |

- No unforced run logged a `KeyError`.
- The 2 deselected settrace variants belong to a separate, known template-exception issue (`tests/debugpy/test_django.py` around line 707). They are not related to this change.
- Before the fix, the unforced original fixture passed 40/40 locally. The natural failure rate is low.
- Not run locally: ARM64 and macOS. Windows x64 3.14.6t with the monitoring backend has a pre-existing local startup stall. See Risks / unknowns.

### Review and lint

- Direct review against the debugpy-eng review rules found no actionable finding. The review was direct only, because the change is a 20-line, test-only diff.
- Review notes:
  - `django/core/management/commands/runserver.py:12` already imports `django.utils.autoreload`. `app.py` imports `runserver` first (line 10). So the new import loads no new module, and startup state does not change.
  - `django` is unpinned (`tests/requirements-base.txt:16`). Every Django version that CI installs has the patched function. This includes 5.2, the newest Django for Python 3.10 and 3.11.
  - `test_django_breakpoint_multiproc` sets no exception filters. So the handled `KeyError` cannot stop the session.
  - The `KeyError` comes from building the module tuple. That step runs before the cached `iter_modules_and_files` call. So a retry starts from a clean state.
- ruff 0.17.7: `ruff check` and `ruff format --check` pass on `tests/test_data/django1/app.py`.

## Decisions

- **2026-12-17:** Use a test-fixture retry (A1). Do not change debugpy runtime code or the test timeout. The cause is in Django and CPython import timing. A longer timeout cannot help, because the server child has already died.
- **2026-12-17:** Retry up to 3 times, then make one final unguarded call. A persistent `KeyError` then still fails visibly.
- **2026-12-17:** Use a non-closing issue reference (`Relates to #494`). Decide #494 closure after merge and free-threaded integration CI evidence. Reopen #494 if the `KeyError` recurs.
- **2026-12-17:** Choose direct review for this low-risk, test-only diff.

## Risks / unknowns

- A future reloader-mode Django test could enable the "raised" or "userUnhandled" exception filters. That test could then report the handled `KeyError`.
- The natural failure rate is low (about 0.14% of free-threaded integration jobs). Real-world confirmation depends on CI after merge.
- There was no local ARM64 or macOS run. The CI hits on Linux ARM64 and Windows ARM64 have the same signature.
- Whether debugpy widens the tail of the race window is not verified. debugpy does not create the race.
- On the local host, Windows x64 3.14.6t (free-threaded) with the monitoring backend stalled in Django startup. It stalled with both the original and the fixed fixture. The stall also hit `--noreload` tests, which never call the wrapper. No `KeyError` was logged. The stall is pre-existing, and this change does not address it. A GIL 3.14.4 build passed the whole file. CI uses 3.14.10 and 3.14.11.
- The race remains in upstream Django. An upstream report needs separate authority.

## Learnings

- When a probe forces a race, do not put probe I/O between the forced mutation and the observed read. A probe lock, or slow traced I/O under settrace, can hide the race.
- A crash of Django's `RUN_MAIN` child shows in the harness only as a BackChannel timeout. Read the child's traceback in the debuggee log before you change a timeout.

## Next steps

1. **Caller:** Archive this plan, commit, push, and publish the one PR with `Relates to #494` through the source publication path. Exit: the archived plan path and the PR URL are recorded.
2. **Source PR Watcher:** After the caller attaches it, reconcile required CI on the PR head. Rerun only for transient or unrelated failures, with normal same-head reruns and no duplicates. Exit: check outcomes and Watcher state are recorded.
3. **Coordinator:** Decide merge. Then decide #494 closure after merge and passing free-threaded integration evidence. Reopen #494 if the `KeyError` recurs. Exit: merge and closure dispositions are recorded.
