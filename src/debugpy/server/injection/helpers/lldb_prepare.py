# This file runs in lldb's Python, not in the target interpreter.

attach_failed = False

_LIBDL_PREFIX = (
    'extern "C" {'
    " void *dlopen(const char *, int);"
    " void *dlsym(void *, const char *);"
    " int usleep(unsigned int);"
    " }"
)

_STATUS_SENTINEL = -99
_DARWIN_PROC_FLAG_TRACED = 2
_DARWIN_SSTOP = 4
_LIBPROC = None


def _emit_diag(message):
    import sys

    sys.stderr.write("debugpy lldb_prepare: " + message + "\n")
    sys.stderr.flush()


def _emit_phase(message):
    import time

    _emit_diag("%s monotonic=%.6f" % (message, time.monotonic()))


def _escape_c_string(value):
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _fmt_addr(value):
    return "none" if value is None else hex(value)


def _darwin_bsd_status(pid):
    import ctypes
    import sys

    global _LIBPROC
    if sys.platform != "darwin" or pid is None or pid <= 0:
        return None

    class BsdInfo(ctypes.Structure):
        _fields_ = [
            ("ids", ctypes.c_uint32 * 12),
            ("comm", ctypes.c_char * 16),
            ("name", ctypes.c_char * 32),
            ("files", ctypes.c_uint32 * 6),
            ("start_sec", ctypes.c_uint64),
            ("start_usec", ctypes.c_uint64),
        ]

    try:
        if _LIBPROC is None:
            _LIBPROC = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        info = BsdInfo()
        size = _LIBPROC.proc_pidinfo(
            int(pid), 3, 0, ctypes.byref(info), ctypes.sizeof(info)
        )
    except OSError:
        return None
    if size != ctypes.sizeof(info):
        return None
    return (
        int(info.ids[0]),
        int(info.ids[1]),
        (int(info.start_sec), int(info.start_usec)),
    )


def _resume_stopped_after_detach(pid, expected_start, pre_stopped=False, timeout=0.15):
    if pre_stopped or expected_start is None or pid is None or pid <= 0:
        return False
    import os
    import signal
    import time

    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        state = _darwin_bsd_status(pid)
        if state is None:
            return False
        flags, status, start = state
        if start != expected_start:
            return False
        if (flags & _DARWIN_PROC_FLAG_TRACED) == 0:
            break
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.005)

    resumed = False
    if status == _DARWIN_SSTOP:
        try:
            os.kill(int(pid), getattr(signal, "SIGCONT", 19))
            resumed = True
        except OSError:
            return resumed
    for delay in (0.005, 0.01, 0.01):
        time.sleep(delay)
        state = _darwin_bsd_status(pid)
        if state is None:
            return resumed
        flags, status, start = state
        if start != expected_start or (flags & _DARWIN_PROC_FLAG_TRACED) != 0:
            return resumed
        if status == _DARWIN_SSTOP:
            try:
                os.kill(int(pid), getattr(signal, "SIGCONT", 19))
                resumed = True
            except OSError:
                return resumed
    if resumed:
        _emit_diag("phase=post-detach sent SIGCONT to pid=%s left in SSTOP" % pid)
    return resumed


def _entry_point_info(target, lldb):
    invalid = getattr(lldb, "LLDB_INVALID_ADDRESS", None)
    module = None
    get_exe = getattr(target, "GetExecutable", None)
    if get_exe is not None:
        exe = get_exe()
        if exe and getattr(exe, "IsValid", lambda: False)():
            find_module = getattr(target, "FindModule", None)
            if find_module is not None:
                module = find_module(exe)
    if not module or not getattr(module, "IsValid", lambda: False)():
        get_module = getattr(target, "GetModuleAtIndex", None)
        if get_module is not None:
            module = get_module(0)
    if not module or not getattr(module, "IsValid", lambda: False)():
        return None, None
    get_entry = getattr(module, "GetObjectFileEntryPointAddress", None)
    if get_entry is None:
        return None, None
    addr = get_entry()
    if not addr or not getattr(addr, "IsValid", lambda: False)():
        return None, None
    load_addr = addr.GetLoadAddress(target)
    if load_addr is None or (invalid is not None and load_addr == invalid):
        return None, None
    return addr, load_addr


def _entry_point_address(target, lldb):
    return _entry_point_info(target, lldb)[1]


def _entry_guard_address(target, entry_sb_addr, entry_pc):
    if entry_pc is None:
        return None
    read_insns = getattr(target, "ReadInstructions", None)
    if read_insns is not None and entry_sb_addr is not None:
        insns = read_insns(entry_sb_addr, 1)
        if insns is not None and getattr(insns, "GetSize", lambda: 0)() >= 1:
            insn0 = insns.GetInstructionAtIndex(0)
            if insn0 is not None and getattr(insn0, "IsValid", lambda: True)():
                if getattr(insn0, "DoesBranch", lambda: False)():
                    return None
                size = getattr(insn0, "GetByteSize", lambda: 0)()
                if size and size > 0:
                    return entry_pc + size
    triple = (getattr(target, "GetTriple", lambda: "")() or "").lower()
    if triple.startswith(("arm64", "aarch64")):
        return entry_pc + 4
    return None


def _install_entry_guards(target, expression_thread, entry_sb_addr, entry_pc):
    guards = []
    tid = expression_thread.GetThreadID()
    create_by_addr = getattr(target, "BreakpointCreateByAddress", None)
    guard_pc = _entry_guard_address(target, entry_sb_addr, entry_pc)
    if create_by_addr is not None and guard_pc is not None:
        bp = create_by_addr(guard_pc)
        if bp is not None and getattr(bp, "IsValid", lambda: False)():
            set_tid = getattr(bp, "SetThreadID", None)
            if set_tid is not None:
                set_tid(tid)
            guards.append(bp)
    create_by_name = getattr(target, "BreakpointCreateByName", None)
    if create_by_name is not None:
        bp = create_by_name("Py_BytesMain")
        if bp is not None and getattr(bp, "IsValid", lambda: False)():
            set_tid = getattr(bp, "SetThreadID", None)
            if set_tid is not None:
                set_tid(tid)
            guards.append(bp)
    return guards


def _remove_entry_guards(target, guards):
    delete_bp = getattr(target, "BreakpointDelete", None)
    if delete_bp is None:
        return
    for bp in guards:
        bp_id = getattr(bp, "GetID", lambda: None)()
        if bp_id is not None:
            delete_bp(bp_id)


def _alloc_status_slot(process, lldb):
    import struct

    alloc = getattr(process, "AllocateMemory", None)
    write = getattr(process, "WriteMemory", None)
    read = getattr(process, "ReadMemory", None)
    dealloc = getattr(process, "DeallocateMemory", None)
    err_cls = getattr(lldb, "SBError", None)
    if None in (alloc, write, read, dealloc, err_cls):
        return None
    invalid = getattr(lldb, "LLDB_INVALID_ADDRESS", None)
    perms = getattr(lldb, "ePermissionsReadable", 4) | getattr(
        lldb, "ePermissionsWritable", 2
    )
    err = err_cls()
    addr = alloc(8, perms, err)
    if err.Fail() or not addr or (invalid is not None and addr == invalid):
        return None
    write_err = err_cls()
    written = write(addr, struct.pack("<i", _STATUS_SENTINEL), write_err)
    if write_err.Fail() or written != 4:
        dealloc(addr)
        return None
    return addr


def _read_status_slot(process, status_addr, lldb):
    import struct

    if status_addr is None:
        return None
    err_cls = getattr(lldb, "SBError", None)
    read = getattr(process, "ReadMemory", None)
    if err_cls is None or read is None:
        return None
    err = err_cls()
    data = read(status_addr, 4, err)
    if err.Fail() or not data or len(data) < 4:
        return None
    return struct.unpack("<i", bytes(data[:4]))[0]


def _free_status_slot(process, status_addr):
    if status_addr is None:
        return
    dealloc = getattr(process, "DeallocateMemory", None)
    if dealloc is not None:
        try:
            dealloc(status_addr)
        except Exception:
            pass


def _unwind_interrupted_expression(expression_thread):
    unwind = getattr(expression_thread, "UnwindInnermostExpression", None)
    if unwind is None:
        return False
    err = unwind()
    if err is not None and getattr(err, "Fail", lambda: False)():
        return False
    return True


def _gpr_register_set(frame):
    get_regs = getattr(frame, "GetRegisters", None)
    if get_regs is None:
        return None
    reg_sets = get_regs()
    if not reg_sets:
        return None
    first = None
    for reg_set in reg_sets:
        if first is None:
            first = reg_set
        name = (reg_set.GetName() or "").lower()
        if "general purpose" in name:
            return reg_set
    return first


_X86_64_SUBREG_PARENTS = {
    "eax": "rax",
    "ax": "rax",
    "ah": "rax",
    "al": "rax",
    "ebx": "rbx",
    "bx": "rbx",
    "bh": "rbx",
    "bl": "rbx",
    "ecx": "rcx",
    "cx": "rcx",
    "ch": "rcx",
    "cl": "rcx",
    "edx": "rdx",
    "dx": "rdx",
    "dh": "rdx",
    "dl": "rdx",
    "esi": "rsi",
    "si": "rsi",
    "sil": "rsi",
    "edi": "rdi",
    "di": "rdi",
    "dil": "rdi",
    "ebp": "rbp",
    "bp": "rbp",
    "bpl": "rbp",
    "esp": "rsp",
    "sp": "rsp",
    "spl": "rsp",
    "eip": "rip",
    "ip": "rip",
    "eflags": "rflags",
    "flags": "rflags",
}


def _read_gprs(frame):
    gpr_set = _gpr_register_set(frame)
    if gpr_set is None:
        return []
    raw = []
    names = set()
    for reg in gpr_set:
        name = reg.GetName()
        value = reg.GetValue()
        if name and value is not None:
            raw.append((name, value))
            names.add(name)
    filtered = []
    for name, value in raw:
        if name in ("wzr", "xzr", "orig_rax", "orig_eax"):
            continue
        if name == "wsp" and "sp" in names:
            continue
        if len(name) >= 2 and name[0] == "w" and name[1:].isdigit():
            if ("x" + name[1:]) in names:
                continue
        parent = _X86_64_SUBREG_PARENTS.get(name)
        if parent is not None and parent in names:
            continue
        if (
            len(name) >= 3
            and name[0] == "r"
            and name[-1] in ("d", "w", "b", "l")
            and name[1:-1].isdigit()
            and name[:-1] in names
        ):
            continue
        filtered.append((name, value))
    return filtered


def _extract_lr(gprs):
    for name, value in gprs:
        if name in ("lr", "x30"):
            return value
    return None


def _capture_thread_snapshot(thread):
    frame = thread.GetFrameAtIndex(0)
    if not frame or not frame.IsValid():
        return None
    gprs = _read_gprs(frame)
    return {
        "tid": thread.GetThreadID(),
        "pc": frame.GetPC(),
        "sp": frame.GetSP(),
        "lr": _extract_lr(gprs),
        "gprs": gprs,
    }


def _find_thread(process, tid):
    get_by_id = getattr(process, "GetThreadByID", None)
    if get_by_id is not None:
        thread = get_by_id(tid)
        if thread and thread.IsValid():
            return thread
    thread = process.GetThreadAtIndex(0)
    if thread and thread.IsValid():
        return thread
    return None


def _thread_matches_snapshot(frame, snapshot):
    cur_pc = frame.GetPC()
    cur_sp = frame.GetSP()
    cur_lr = _extract_lr(_read_gprs(frame)) if snapshot["lr"] is not None else None
    matched = (
        cur_pc == snapshot["pc"]
        and cur_sp == snapshot["sp"]
        and (snapshot["lr"] is None or cur_lr == snapshot["lr"])
    )
    return matched, cur_pc, cur_sp, cur_lr


def _write_gprs(frame, snapshot):
    gpr_set = _gpr_register_set(frame)
    if gpr_set is not None and snapshot["gprs"]:
        saved = dict(snapshot["gprs"])
        for reg in gpr_set:
            name = reg.GetName()
            if name not in saved:
                continue
            target_val = saved[name]
            if reg.GetValue() != target_val:
                reg.SetValueFromCString(target_val)
    if frame.GetPC() != snapshot["pc"]:
        set_pc = getattr(frame, "SetPC", None)
        if set_pc is not None:
            set_pc(snapshot["pc"])


def _exited_states(lldb):
    return tuple(
        s
        for s in (
            getattr(lldb, "eStateExited", None),
            getattr(lldb, "eStateDetached", None),
            getattr(lldb, "eStateUnloaded", None),
        )
        if s is not None
    )


def _verify_and_restore_thread(process, snapshot, entry_pc, lldb, phase):
    if snapshot is None or not process or not process.IsValid():
        return True, None
    state = getattr(process, "GetState", lambda: None)()
    if state in _exited_states(lldb):
        msg = "phase=%s process no longer attached (state=%r)" % (phase, state)
        _emit_diag(msg)
        return False, msg
    running_state = getattr(lldb, "eStateRunning", None)
    if running_state is not None and state == running_state:
        stop_fn = getattr(process, "Stop", None)
        if stop_fn is not None:
            stop_fn()
            state = process.GetState()
    thread = _find_thread(process, snapshot["tid"])
    if thread is None:
        msg = "phase=%s thread %s unavailable (state=%r)" % (
            phase,
            hex(snapshot["tid"]),
            state,
        )
        _emit_diag(msg)
        return False, msg
    stop_reason = getattr(thread, "GetStopReason", lambda: None)()
    frame = thread.GetFrameAtIndex(0)
    if not frame or not frame.IsValid():
        msg = "phase=%s frame 0 invalid (state=%r stop_reason=%r)" % (
            phase,
            state,
            stop_reason,
        )
        _emit_diag(msg)
        return False, msg
    matched, cur_pc, cur_sp, cur_lr = _thread_matches_snapshot(frame, snapshot)
    if matched:
        return True, None
    at_entry = entry_pc is not None and cur_pc == entry_pc
    _emit_diag(
        "phase=%s register mismatch (at_entry=%s state=%r stop_reason=%r "
        "orig_pc=%s cur_pc=%s entry_pc=%s orig_sp=%s cur_sp=%s)"
        % (
            phase,
            at_entry,
            state,
            stop_reason,
            _fmt_addr(snapshot["pc"]),
            _fmt_addr(cur_pc),
            _fmt_addr(entry_pc),
            _fmt_addr(snapshot["sp"]),
            _fmt_addr(cur_sp),
        )
    )
    for _ in range(2):
        _write_gprs(frame, snapshot)
        thread = _find_thread(process, snapshot["tid"])
        if thread is None:
            break
        frame = thread.GetFrameAtIndex(0)
        if not frame or not frame.IsValid():
            break
        matched, cur_pc, cur_sp, cur_lr = _thread_matches_snapshot(frame, snapshot)
        if matched:
            _emit_diag(
                "phase=%s restored thread registers to orig_pc=%s orig_sp=%s"
                % (phase, _fmt_addr(cur_pc), _fmt_addr(cur_sp))
            )
            return True, None
    msg = (
        "phase=%s failed to restore thread registers before detach "
        "(orig_pc=%s cur_pc=%s entry_pc=%s orig_sp=%s cur_sp=%s orig_lr=%s cur_lr=%s "
        "state=%r stop_reason=%r)"
        % (
            phase,
            _fmt_addr(snapshot["pc"]),
            _fmt_addr(cur_pc),
            _fmt_addr(entry_pc),
            _fmt_addr(snapshot["sp"]),
            _fmt_addr(cur_sp),
            snapshot["lr"],
            cur_lr,
            state,
            stop_reason,
        )
    )
    _emit_diag(msg)
    return False, msg


def _configure_expression_options(options, lldb):
    if hasattr(options, "SetFetchDynamicValue"):
        no_dynamic = getattr(lldb, "eNoDynamicValues", None)
        if no_dynamic is not None:
            options.SetFetchDynamicValue(no_dynamic)
        else:
            options.SetFetchDynamicValue()
    if hasattr(options, "SetLanguage") and hasattr(lldb, "eLanguageTypeC_plus_plus"):
        options.SetLanguage(lldb.eLanguageTypeC_plus_plus)
    if hasattr(options, "SetPrefix"):
        options.SetPrefix(_LIBDL_PREFIX)
    if hasattr(options, "SetTryAllThreads"):
        options.SetTryAllThreads(False)
    if hasattr(options, "SetStopOthers"):
        options.SetStopOthers(True)
    if hasattr(options, "SetUnwindOnError"):
        options.SetUnwindOnError(True)
    if hasattr(options, "SetIgnoreBreakpoints"):
        options.SetIgnoreBreakpoints(False)
    if hasattr(options, "SetTrapExceptions"):
        options.SetTrapExceptions(False)
    if hasattr(options, "SetSuppressPersistentResult"):
        options.SetSuppressPersistentResult(True)


def _unlink_marker(detach_marker):
    if not detach_marker:
        return
    import os

    try:
        os.unlink(detach_marker)
    except OSError:
        pass


def load_lib_and_attach(debugger, command, result, internal_dict):
    import shlex
    import time
    import lldb

    global attach_failed
    attach_failed = False
    args = shlex.split(command)
    dll, is_debug, python_code, show_debug_info = args[:4]
    verbose = int(show_debug_info) != 0
    if verbose:
        _emit_phase("phase=helper-entry")

    rest = args[4:]
    detach_marker = None
    pre_stopped = False
    while rest:
        if len(rest) >= 2 and rest[-2] == "--detach-marker":
            detach_marker = rest[-1]
            rest = rest[:-2]
        elif rest[-1] == "--pre-stopped":
            pre_stopped = True
            rest = rest[:-1]
        else:
            break

    target = debugger.GetSelectedTarget()
    process = target.GetProcess()
    snapshot = None
    entry_pc = None
    guards = []
    status_addr = None
    attached_pid = getattr(process, "GetProcessID", lambda: None)()
    attached_state = _darwin_bsd_status(attached_pid)
    attached_start = attached_state[2] if attached_state is not None else None
    try:
        if rest:
            import json

            path, pid, identity, deadline = rest[:4]
            scope = {"__file__": path, "__name__": "_debugpy_native_identity"}
            with open(path, encoding="utf-8") as stream:
                exec(compile(stream.read(), path, "exec"), scope)
            # SBProcess retains the attached task. Validate that process before
            # the first EvaluateExpression/dlopen, never a later reopened PID.
            actual_pid = process.GetProcessID()
            if actual_pid != int(pid) or scope["process_identity"](
                actual_pid
            ) != json.loads(identity):
                raise RuntimeError(
                    "PID attach target identity changed after native attach"
                )
            deadline = float(deadline) or None
        else:
            deadline = None

        expression_thread = process.GetThreadAtIndex(0)
        if not expression_thread.IsValid() or not process.SetSelectedThreadByIndexID(
            expression_thread.GetIndexID()
        ):
            raise RuntimeError("LLDB could not select the target's initial thread")

        entry_sb_addr, entry_pc = _entry_point_info(target, lldb)
        snapshot = _capture_thread_snapshot(expression_thread)
        if verbose:
            _emit_phase(
                "phase=pre-expr pid=%s threads=%s orig_pc=%s orig_sp=%s entry_pc=%s"
                % (
                    process.GetProcessID(),
                    getattr(process, "GetNumThreads", lambda: "?")(),
                    _fmt_addr(snapshot["pc"]) if snapshot else "none",
                    _fmt_addr(snapshot["sp"]) if snapshot else "none",
                    _fmt_addr(entry_pc),
                )
            )

        options = lldb.SBExpressionOptions()
        _configure_expression_options(options, lldb)
        left = 10 if deadline is None else deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("Original PID attach deadline expired")
        options.SetTimeoutInMicroSeconds(max(1, min(int(left * 1000000), 0xFFFFFFFF)))

        guards = _install_entry_guards(
            target, expression_thread, entry_sb_addr, entry_pc
        )
        status_addr = _alloc_status_slot(process, lldb)
        status_ptr_expr = (
            "(int *)0x%x" % status_addr if status_addr is not None else "(int *)0"
        )
        # Let any thread spawned inside DoAttach hit LLDB's internal
        # _pthread_start breakpoint and become suspended while Thread 0 is
        # still inside usleep, rather than racing with Thread 0's return to
        # LC_MAIN (_main) on Apple LLDB (rdar://180565704).
        settle_expr = (
            " if (__rc == 0) { (void)usleep(15000); (void)usleep(15000); }"
            if left > 0.25
            else ""
        )
        expression = (
            "({"
            " int *__st = %s;"
            ' void *__h = dlopen("%s", 2);'
            " int (*__fn)(bool, const char *, bool) = __h ?"
            ' (int (*)(bool, const char *, bool))dlsym(__h, "DoAttach") :'
            " (int (*)(bool, const char *, bool))0;"
            ' int __rc = __h ? (__fn ? __fn((bool)%s, "%s", (bool)%s) : -3) : -2;'
            " if (__st) *__st = __rc;"
            "%s"
            " __rc;"
            " })"
            % (
                status_ptr_expr,
                _escape_c_string(dll),
                is_debug,
                _escape_c_string(python_code),
                show_debug_info,
                settle_expr,
            )
        )
        try:
            if verbose:
                _emit_phase("phase=evaluate-start")
            value = target.EvaluateExpression(expression, options)
            if verbose:
                _emit_phase("phase=evaluate-end")
            guard_hits = sum(getattr(bp, "GetHitCount", lambda: 0)() for bp in guards)
            slot_rc = _read_status_slot(process, status_addr, lldb)
        finally:
            _remove_entry_guards(target, guards)
            guards = []
            _free_status_slot(process, status_addr)
            status_addr = None

        if value.GetError().Fail():
            if guard_hits > 0 and slot_rc is not None and slot_rc != _STATUS_SENTINEL:
                _unwind_interrupted_expression(expression_thread)
                restored, restore_err = _verify_and_restore_thread(
                    process, snapshot, entry_pc, lldb, "post-expr"
                )
                _emit_diag(
                    "phase=post-expr recovered from entry-point step-over via "
                    "guard breakpoint (rc=%d)" % slot_rc
                )
                if not restored:
                    raise RuntimeError(restore_err)
                ret = slot_rc
            else:
                if guard_hits > 0:
                    _unwind_interrupted_expression(expression_thread)
                _verify_and_restore_thread(
                    process, snapshot, entry_pc, lldb, "post-expr"
                )
                err_msg = str(value.GetError())
                _emit_diag("phase=post-expr expression failed")
                raise RuntimeError(err_msg)
        else:
            restored, restore_err = _verify_and_restore_thread(
                process, snapshot, entry_pc, lldb, "post-expr"
            )
            if not restored:
                raise RuntimeError(restore_err)
            ret = value.GetValueAsSigned(-1)
        if ret == -2:
            raise RuntimeError("dlopen failed to load native attach library")
        if ret == -3:
            raise RuntimeError("dlsym failed to resolve DoAttach")
        if ret != 0:
            raise RuntimeError("DoAttach failed with status %d" % ret)
    except BaseException as exc:
        attach_failed = True
        result.SetError(str(exc))
    finally:
        try:
            _remove_entry_guards(target, guards)
            _free_status_slot(process, status_addr)
            if process and process.IsValid():
                state = getattr(process, "GetState", lambda: None)()
                if state not in _exited_states(lldb):
                    if snapshot is not None:
                        restored, restore_err = _verify_and_restore_thread(
                            process, snapshot, entry_pc, lldb, "pre-detach"
                        )
                        if not restored and not attach_failed:
                            attach_failed = True
                            result.SetError(restore_err)
                    if verbose:
                        _emit_phase("phase=detach-start")
                    error = process.Detach()
                    if verbose:
                        _emit_phase("phase=detach-end")
                    if error.Fail():
                        detach_msg = "Native PID attach detach failed: " + str(error)
                        _emit_diag("phase=detach " + detach_msg)
                        if not attach_failed:
                            attach_failed = True
                            result.SetError(detach_msg)
                    else:
                        _resume_stopped_after_detach(
                            attached_pid, attached_start, pre_stopped=pre_stopped
                        )
        finally:
            _unlink_marker(detach_marker)


def __lldb_init_module(debugger, internal_dict):
    debugger.HandleCommand(
        "command script add -f lldb_prepare.load_lib_and_attach load_lib_and_attach"
    )
