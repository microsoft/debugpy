# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import dis
import sys

import pytest

from debugpy.server.tracing import pycompat
from debugpy.server.tracing.data_breakpoints import (
    BoundGlobal,
    BoundLocal,
    DataBreakpoint,
    DataBreakpoints,
)

pytestmark = pytest.mark.skipif(
    sys.version_info < (3, 12),
    reason="Data breakpoints require Python 3.12+",
)


def _capture_frame(source, globals_dict=None, locals_dict=None):
    ns = {} if globals_dict is None else globals_dict
    ns.setdefault("_capture", lambda: sys._getframe(1))
    code = compile(source, "<test-data-bp>", "exec")
    if locals_dict is None:
        exec(code, ns)
    else:
        exec(code, ns, locals_dict)
    return ns["_frame"], ns


def test_global_store_offsets_decodes_store_global_store_name_and_extended_arg():
    ns = {}
    exec(
        "\n".join(
            [
                "x = 0",
                "y = 0",
                "def writer():",
                "    global x, y",
                "    local_only = 1",
                "    x = 2",
                "    y += 3",
                "    x, y = 4, 5",
                "    [x := i for i in range(2)]",
                "    return local_only",
                "def pure_local():",
                "    x = 1",
                "    return x",
            ]
        ),
        ns,
    )
    writer_stores = pycompat.global_store_offsets(ns["writer"].__code__)
    expected_writer = {
        instr.offset: (instr.argval, False)
        for instr in dis.get_instructions(ns["writer"].__code__)
        if instr.opname == "STORE_GLOBAL"
    }
    assert writer_stores == expected_writer
    assert {name for name, _ in writer_stores.values()} == {"x", "y"}
    assert all(not is_name for _, is_name in writer_stores.values())
    assert pycompat.global_store_offsets(ns["pure_local"].__code__) == {}

    mod_code = compile("a = 1\nb = 2\n", "<mod>", "exec")
    mod_stores = pycompat.global_store_offsets(mod_code)
    assert set(mod_stores.values()) == {("a", True), ("b", True)}

    many_lines = [f"v{i} = {i}" for i in range(270)]
    big_code = compile(
        "def big():\n    global v265\n"
        + "".join(f"    v{i} = 0\n" for i in range(270))
        + "    v265 = 1\n",
        "<big>",
        "exec",
    )
    big_fn_code = next(
        c for c in big_code.co_consts if getattr(c, "co_name", "") == "big"
    )
    big_stores = pycompat.global_store_offsets(big_fn_code)
    assert set(big_stores.values()) == {("v265", False)}
    expected_big = {
        instr.offset: (instr.argval, False)
        for instr in dis.get_instructions(big_fn_code)
        if instr.opname == "STORE_GLOBAL"
    }
    assert big_stores == expected_big

    many_mod_code = compile("\n".join(many_lines), "<big-mod>", "exec")
    many_mod_stores = pycompat.global_store_offsets(many_mod_code)
    assert ("v265", True) in many_mod_stores.values()


def test_discover_scopes_shadowing_and_global_lifetime():
    watches = DataBreakpoints()
    stop_token = object()

    # Module top-level frame: Locals, Globals, and frameId-only all bind global.
    mod_frame, mod_ns = _capture_frame("g = 1\n_frame = _capture()\n")
    id_local = watches.discover(mod_frame, 1, 10, stop_token, "g", scope="local")
    id_global = watches.discover(mod_frame, 1, 10, stop_token, "g", scope="global")
    id_auto = watches.discover(mod_frame, 1, 10, stop_token, "g", scope=None)
    assert id_local == id_global == id_auto
    assert watches.target_kind(id_global) == "global"

    with pytest.raises(ValueError, match="module-global"):
        watches.discover(mod_frame, 1, 10, stop_token, "missing", scope="global")

    # Function frame: local shadows global for scope=None and scope="local",
    # while scope="global" binds the module global and scope=None falls back
    # to non-shadowed globals.
    fn_frame, fn_ns = _capture_frame(
        "shared = 1\nonly_global = 2\nclosed = 3\n"
        "def f():\n"
        "    shared = 10\n"
        "    closed = 20\n"
        "    inner = lambda: closed\n"
        "    return _capture(), inner\n"
        "_frame, _inner = f()\n"
    )
    local_shared = watches.discover(
        fn_frame, 2, 10, stop_token, "shared", scope="local"
    )
    auto_shared = watches.discover(fn_frame, 2, 10, stop_token, "shared", scope=None)
    global_shared = watches.discover(
        fn_frame, 2, 10, stop_token, "shared", scope="global"
    )
    auto_global = watches.discover(
        fn_frame, 2, 10, stop_token, "only_global", scope=None
    )
    explicit_global = watches.discover(
        fn_frame, 2, 10, stop_token, "only_global", scope="global"
    )
    assert local_shared == auto_shared
    assert watches.target_kind(local_shared) == "local"
    assert watches.target_kind(global_shared) == "global"
    assert global_shared != local_shared
    assert auto_global == explicit_global
    assert watches.target_kind(auto_global) == "global"

    with pytest.raises(ValueError, match="local variable"):
        watches.discover(fn_frame, 2, 10, stop_token, "only_global", scope="local")
    # Closure cell shadows module global `closed` for scope=None; explicit
    # scope="global" still binds the module global.
    with pytest.raises(ValueError, match="local variable"):
        watches.discover(fn_frame, 2, 10, stop_token, "closed", scope=None)
    assert (
        watches.target_kind(
            watches.discover(fn_frame, 2, 10, stop_token, "closed", scope="global")
        )
        == "global"
    )

    # Class-body frame: f_locals is not f_globals. Local scope rejects class
    # bindings, scope=None respects class-local shadowing, and Globals scope
    # binds the module global.
    cls_frame, _ = _capture_frame(
        "shared = 1\nouter = 2\n"
        "class C:\n"
        "    shared = 99\n"
        "    captured = _capture()\n"
        "_frame = C.captured\n"
    )
    with pytest.raises(ValueError, match="ordinary Python function"):
        watches.discover(cls_frame, 3, 10, stop_token, "shared", scope="local")
    with pytest.raises(ValueError, match="ordinary Python function"):
        watches.discover(cls_frame, 3, 10, stop_token, "shared", scope=None)
    cls_global_shared = watches.discover(
        cls_frame, 3, 10, stop_token, "shared", scope="global"
    )
    cls_auto_outer = watches.discover(cls_frame, 3, 10, stop_token, "outer", scope=None)
    assert watches.target_kind(cls_global_shared) == "global"
    assert watches.target_kind(cls_auto_outer) == "global"

    # Binding a global does not require PY_RETURN/PY_UNWIND tracking and
    # survives retire_frame and retire_thread.
    initial_token = watches.global_watch_token
    bp = DataBreakpoint.prepare(global_shared, "", "")
    results, _ = watches.replace([bp], lambda _: fn_frame)
    assert len(results) == 1 and results[0]["verified"] is True
    assert watches.active_global_names() == frozenset({"shared"})
    assert watches.global_watch_token is not initial_token
    assert not watches.has_live_targets()
    assert not watches.tracks(fn_frame.f_code)

    retired_frame, expired = watches.retire_frame(fn_frame)
    assert retired_frame == [] and expired == []
    assert watches.retire_thread(10) == []
    assert watches.active_global_names() == frozenset({"shared"})

    # Clearing returns BoundGlobal so tracer drops globals_dict outside _cvar.
    token_before_clear = watches.global_watch_token
    cleared = watches.clear()
    assert any(isinstance(t, BoundGlobal) and t.globals_dict is fn_ns for t in cleared)
    assert not any(isinstance(t, BoundLocal) for t in cleared)
    assert watches.active_global_names() == frozenset()
    assert watches.global_watch_token is not token_before_clear


def test_matching_isolates_modules_and_store_name_namespaces():
    watches = DataBreakpoints()
    stop_token = object()
    mod_a = {"shared": 0}
    mod_b = {"shared": 0, "_capture": lambda: sys._getframe(1)}
    frame_a, _ = _capture_frame("_frame = _capture()\n", globals_dict=mod_a)
    data_id = watches.discover(frame_a, 1, 1, stop_token, "shared", scope="global")
    bp = DataBreakpoint.prepare(data_id, "", "")
    results, _ = watches.replace([bp], lambda _: frame_a)
    assert results[0]["verified"] is True

    # STORE_GLOBAL in mod_a matches; same code executed with mod_b does not.
    writer_code = compile(
        "def w():\n    global shared\n    shared = 1\n    return _capture()\n",
        "<w>",
        "exec",
    )
    exec(writer_code, mod_a)
    exec(writer_code, mod_b)
    w_frame_a = mod_a["w"]()
    w_frame_b = mod_b["w"]()
    store_global_offset = next(iter(pycompat.global_store_offsets(w_frame_a.f_code)))
    assert watches.is_store(w_frame_a.f_code, store_global_offset)
    assert watches.may_match(w_frame_a, store_global_offset)
    assert watches.matching(w_frame_a, store_global_offset) == (bp,)
    assert not watches.may_match(w_frame_b, store_global_offset)
    assert watches.matching(w_frame_b, store_global_offset) == ()

    # STORE_NAME matches when f_locals is mod_a, and does NOT match when
    # f_locals is a separate dict (e.g. class body or exec with custom locals).
    name_code = compile("shared = 1\n_frame = _capture()\n", "<name>", "exec")
    store_name_offset = next(
        off
        for off, (name, is_name) in pycompat.global_store_offsets(name_code).items()
        if name == "shared" and is_name
    )
    exec(name_code, mod_a)
    top_frame = mod_a["_frame"]
    assert watches.may_match(top_frame, store_name_offset)
    assert watches.matching(top_frame, store_name_offset) == (bp,)

    custom_locals = {}
    exec(name_code, mod_a, custom_locals)
    isolated_frame = custom_locals["_frame"]
    assert not watches.may_match(isolated_frame, store_name_offset)
    assert watches.matching(isolated_frame, store_name_offset) == ()
