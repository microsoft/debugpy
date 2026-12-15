# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Single home for Python-version branching used by the tracing engine.

debugpy's tracer supports CPython 3.10 through 3.15, which span several
incompatible introspection APIs. Rather than scatter ``sys.version_info``
checks and ``getattr`` fallbacks across ``tracer``, ``settrace_engine``,
``frames`` and ``stepping``, the per-version quirks are localized here so each
call site reads as a plain capability call. This module imports nothing from
debugpy (only the stdlib), so it is safe to import from anywhere in the package
without risking an import cycle.

Quirks covered:

- ``MONITORING_AVAILABLE`` — ``sys.monitoring`` (PEP 669) exists on 3.12+; below
  that the tracer falls back to ``sys.settrace``.
- ``code_qualname`` — ``code.co_qualname`` was added in 3.11; on 3.10 the
  qualified name is reconstructed from the frame's ``self`` / ``cls`` locals.
- ``sync_locals_to_frame`` — before 3.13 ``frame.f_locals`` is a snapshot, so
  writes made via ``exec`` must be flushed back with ``PyFrame_LocalsToFast``;
  on 3.13+ ``f_locals`` is a live proxy and this is a no-op.
- ``instruction_positions`` — ``dis.Instruction.positions`` was added in 3.11;
  on 3.10 the caller's tracked ``starts_line`` is used as the line fallback.
- ``code_position`` — source ranges for a bytecode offset, when available.
- Bytecode layout helpers normalize call operands, function creation, predicted
  instruction offsets and comprehension inlining for static target discovery,
  and fast-local store operands for data breakpoints.
"""

from __future__ import annotations

import dis
import inspect
import sys
from itertools import islice
from types import CodeType, FrameType
from typing import NamedTuple, TypeVar

MONITORING_AVAILABLE: bool = sys.version_info >= (3, 12)
"""True if ``sys.monitoring`` (PEP 669) is available (CPython 3.12+)."""

is_gil_enabled = getattr(sys, "_is_gil_enabled", lambda: True)

COMPREHENSIONS_INLINED: bool = sys.version_info >= (3, 12)
"""True if list/set/dict comprehensions share their enclosing code object."""

_T = TypeVar("_T")


class CallStackLayout(NamedTuple):
    argument_count: int
    callable_count: int
    keyword_names_count: int


class FunctionStackLayout(NamedTuple):
    qualname_count: int
    attribute_count: int


class JumpStackLayout(NamedTuple):
    target: int
    taken_effect: int
    fallthrough_effect: int | None


def jump_stack_layout(instruction: dis.Instruction) -> JumpStackLayout | None:
    """Describe ordinary jumps, excluding iterator and exception transfers."""
    op = instruction.opname
    if not op.startswith(("JUMP", "POP_JUMP")):
        return None
    return JumpStackLayout(
        instruction.argval,
        dis.stack_effect(instruction.opcode, instruction.arg, jump=True),
        (
            dis.stack_effect(instruction.opcode, instruction.arg, jump=False)
            if "IF" in op
            else None
        ),
    )


def iterator_stack_depth(instruction: dis.Instruction) -> int:
    """Locate the iterator beneath SEND/FOR_ITER operands and cached next slot."""
    depth = 1 if instruction.opname == "FOR_ITER" else 2
    if sys.version_info >= (3, 15) and instruction.opname in ("FOR_ITER", "SEND"):
        depth += 1
    return depth


def call_stack_layout(instruction: dis.Instruction) -> CallStackLayout | None:
    """Describe operands popped by a call, or return None for a non-call."""
    op = instruction.opname
    if op not in (
        "CALL",
        "CALL_KW",
        "CALL_FUNCTION",
        "CALL_METHOD",
        "CALL_FUNCTION_KW",
        "CALL_FUNCTION_EX",
    ):
        return None
    argument_count = instruction.arg or 0
    if op == "CALL_FUNCTION_EX":
        argument_count = (
            2 if sys.version_info >= (3, 14) else 1 + (instruction.arg & 1)
        )
    callable_count = (
        1
        if op in ("CALL_FUNCTION", "CALL_FUNCTION_KW")
        or (op == "CALL_FUNCTION_EX" and sys.version_info < (3, 11))
        else 2
    )
    return CallStackLayout(
        argument_count,
        callable_count,
        int(op in ("CALL_KW", "CALL_FUNCTION_KW")),
    )


def function_stack_layout(instruction: dis.Instruction) -> FunctionStackLayout:
    """Describe MAKE_FUNCTION's operands above and below its code object."""
    attribute_count = 0
    if sys.version_info < (3, 13):
        assert instruction.arg is not None
        attribute_count = instruction.arg.bit_count()
    return FunctionStackLayout(
        qualname_count=int(sys.version_info < (3, 11)),
        attribute_count=attribute_count,
    )


def callable_stack_pair(value: _T, null: _T) -> tuple[_T, _T]:
    """Return a callable and NULL marker in the runtime's stack order."""
    return (value, null) if sys.version_info >= (3, 13) else (null, value)


def predicted_instruction_offset(
    instruction: dis.Instruction, previous: dis.Instruction | None
) -> int | None:
    """Return the preceding opcode that may remain in f_lasti during execution."""
    if (
        sys.version_info < (3, 11)
        and previous is not None
        and (previous.opname, instruction.opname)
        in {
            ("DICT_MERGE", "CALL_FUNCTION_EX"),
            ("GET_ITER", "CALL_FUNCTION"),
            ("GET_ITER", "FOR_ITER"),
        }
    ):
        return previous.offset
    return None


def instruction_line(instruction: dis.Instruction, fallback_line: int) -> int:
    """Track source lines across integer and boolean starts_line APIs."""
    if instruction.starts_line:
        return getattr(instruction, "line_number", instruction.starts_line)
    return fallback_line


def is_raise_with_history_instruction(code: CodeType, offset: int) -> bool:
    """Distinguish a new raise of an existing exception from propagation."""
    bytecode = code.co_code
    if offset < 0:
        return bool(code.co_flags & inspect.CO_GENERATOR)
    if not 0 <= offset < len(bytecode) - 1:
        return False
    opname = dis.opname[bytecode[offset]]
    if code.co_flags & inspect.CO_GENERATOR and (
        opname == "RETURN_GENERATOR"
        or (
            opname == "POP_TOP"
            and offset >= 2
            and dis.opname[bytecode[offset - 2]] == "RETURN_GENERATOR"
        )
    ):
        return True
    if opname == "RAISE_VARARGS":
        return bytecode[offset + 1] != 0
    if opname == "YIELD_VALUE":
        if sys.version_info < (3, 11):
            return True  # Delegating generators use a separate YIELD_FROM opcode.
        offset += 2
        if offset >= len(bytecode) - 1:
            return False
        opname = dis.opname[bytecode[offset]]
    # RESUME's low two bits distinguish a direct yield (1) from delegation
    # through yield from (2) or await (3).
    return opname == "RESUME" and bytecode[offset + 1] & 3 == 1


def is_yield_instruction(code: CodeType, offset: int) -> bool:
    """Whether settrace reports a yield site (which can also unwind on throw)."""
    if offset < 0:
        return False
    # Before 3.11, YIELD_FROM backs f_lasti up so delegation can resume there.
    if (
        sys.version_info < (3, 11)
        and offset + 2 < len(code.co_code)
        and dis.opname[code.co_code[offset + 2]] == "YIELD_FROM"
    ):
        return True
    opname = dis.opname[code.co_code[offset]]
    # Newer runtimes can advance f_lasti to RESUME before reporting a yield
    # or an exception injected into the suspended generator.
    if opname == "RESUME" and offset >= 2:
        return dis.opname[code.co_code[offset - 2]] == "YIELD_VALUE"
    return opname in (
        "YIELD_VALUE",
        "YIELD_FROM",
    )


def code_qualname(code, frame: FrameType | None = None) -> str:
    """Return the qualified name of a code object.

    ``code.co_qualname`` was added in Python 3.11 and is returned directly when
    present. On Python 3.10 it is absent: if a ``frame`` is supplied, the
    qualified name is reconstructed from the bound ``self`` / ``cls`` in the
    frame's locals; otherwise the unqualified ``co_name`` is returned.
    """
    qualname = getattr(code, "co_qualname", None)
    if qualname is not None:
        return qualname
    if frame is not None:
        locals_ = frame.f_locals
        if "self" in locals_:
            return f"{type(locals_['self']).__qualname__}.{code.co_name}"
        if "cls" in locals_:
            return f"{locals_['cls'].__qualname__}.{code.co_name}"
    return code.co_name


def sync_locals_to_frame(frame: FrameType) -> None:
    """Flush ``frame.f_locals`` mutations back into the frame's fast locals.

    Before Python 3.13 ``frame.f_locals`` returns a snapshot, so changes made by
    ``exec()`` against it do not take effect when the frame resumes unless copied
    back with ``PyFrame_LocalsToFast``. On 3.13+ ``f_locals`` is a live
    ``FrameLocalsProxy`` that propagates changes, so this is a no-op.
    """
    if sys.version_info >= (3, 13):
        return
    import ctypes

    ctypes.pythonapi.PyFrame_LocalsToFast(
        ctypes.py_object(frame), ctypes.c_int(0)
    )


def instruction_positions(instr, fallback_line):
    """Return ``(lineno, end_lineno, col_offset, end_col_offset)`` for an instr.

    ``dis.Instruction.positions`` was added in Python 3.11. When present its
    fields are returned as-is. On Python 3.10 the attribute is absent, so the
    caller-tracked ``fallback_line`` (from ``instr.starts_line``) is used for
    both the start and end line, and the column offsets are ``None``.
    """
    positions = getattr(instr, "positions", None)
    if positions is not None:
        return (
            positions.lineno,
            positions.end_lineno,
            positions.col_offset,
            positions.end_col_offset,
        )
    return fallback_line, fallback_line, None, None


def code_position(
    code: CodeType, offset: int
) -> tuple[int | None, int | None, int | None, int | None] | None:
    """Return a bytecode offset's source range, or None without position data."""
    positions = getattr(code, "co_positions", None)
    if positions is None or offset < 0 or offset % 2:
        return None
    # co_positions includes inline caches, one entry per two-byte code unit.
    return next(islice(positions(), offset // 2, offset // 2 + 1), None)


def executable_positions(code: CodeType):
    """Yield real instruction offsets and source ranges, excluding entry markers."""
    line = code.co_firstlineno
    for instruction in dis.get_instructions(code):
        line = instruction_line(instruction, line)
        if instruction.opname in ("RESUME", "RETURN_GENERATOR", "CACHE", "EXTENDED_ARG"):
            continue
        yield instruction.offset, instruction_positions(instruction, line)


def fast_local_store_offsets(code: CodeType) -> dict[str, frozenset[int]]:
    """Map unambiguous fast-local assignments to their bytecode offsets."""
    offsets: dict[str, set[int]] = {}
    ambiguous = set(code.co_cellvars) | set(code.co_freevars)
    for instruction in dis.get_instructions(code):
        op = instruction.opname
        operand = instruction.argval
        if op in ("LOAD_FAST_AND_CLEAR", "STORE_FAST_MAYBE_NULL"):
            # Inlined comprehensions can save and temporarily shadow a slot.
            ambiguous.add(operand)
            continue
        if op == "STORE_FAST":
            names = (operand,)
        elif op == "STORE_FAST_LOAD_FAST":
            names = operand[:1]
        elif op == "STORE_FAST_STORE_FAST":
            names = operand
        else:
            continue
        if len(set(names)) != len(names):
            ambiguous.update(names)
        for name in names:
            offsets.setdefault(name, set()).add(instruction.offset)
    return {
        name: frozenset(stores)
        for name, stores in offsets.items()
        if name not in ambiguous
    }


def global_store_offsets(code: CodeType) -> dict[int, tuple[str, bool]]:
    """Map global/module-name store offsets to ``(name, is_name_store)``.

    ``STORE_GLOBAL`` writes to ``frame.f_globals`` (``is_name_store=False``);
    ``STORE_NAME`` writes to ``frame.f_locals`` (``is_name_store=True``), which
    hits a module's globals dictionary only when ``frame.f_locals`` is that
    dictionary.
    """
    if not code.co_names:
        return {}
    offsets: dict[int, tuple[str, bool]] = {}
    for instruction in dis.get_instructions(code):
        op = instruction.opname
        if op == "STORE_GLOBAL":
            offsets[instruction.offset] = (instruction.argval, False)
        elif op == "STORE_NAME":
            offsets[instruction.offset] = (instruction.argval, True)
    return offsets
