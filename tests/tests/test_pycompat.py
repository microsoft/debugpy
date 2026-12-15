# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Bytecode compatibility helpers do not depend on debugger state."""

import dis
import sys
from types import SimpleNamespace

import pytest

from debugpy.server.tracing import pycompat


@pytest.fixture
def runtime(monkeypatch):
    def use(version):
        monkeypatch.setattr(pycompat, "sys", SimpleNamespace(version_info=version))

    return use


@pytest.mark.parametrize(
    "version,op,arg,expected",
    [
        ((3, 10), "CALL_FUNCTION", 2, (2, 1, 0)),
        ((3, 10), "CALL_METHOD", 2, (2, 2, 0)),
        ((3, 10), "CALL_FUNCTION_KW", 2, (2, 1, 1)),
        ((3, 10), "CALL_FUNCTION_EX", 0, (1, 1, 0)),
        ((3, 10), "CALL_FUNCTION_EX", 1, (2, 1, 0)),
        ((3, 11), "CALL", 0, (0, 2, 0)),
        ((3, 11), "CALL_FUNCTION_EX", 0, (1, 2, 0)),
        ((3, 12), "CALL_FUNCTION_EX", 1, (2, 2, 0)),
        ((3, 13), "CALL", 2, (2, 2, 0)),
        ((3, 13), "CALL_KW", 2, (2, 2, 1)),
        ((3, 14), "CALL_FUNCTION_EX", 0, (2, 2, 0)),
        ((3, 14), "CALL_FUNCTION_EX", 1, (2, 2, 0)),
        ((3, 14), "CALL_KW", 2, (2, 2, 1)),
    ],
)
def test_call_stack_operands(runtime, version, op, arg, expected):
    runtime(version)
    instruction = SimpleNamespace(opname=op, arg=arg)
    assert pycompat.call_stack_layout(instruction) == expected


@pytest.mark.parametrize("op", ["LOAD_GLOBAL", "PRECALL", "KW_NAMES", "SEND"])
def test_non_call_has_no_call_stack_layout(op):
    assert pycompat.call_stack_layout(SimpleNamespace(opname=op)) is None


@pytest.mark.parametrize(
    "version,flags,expected",
    [
        ((3, 10), 0, (1, 0)),
        ((3, 10), 15, (1, 4)),
        ((3, 11), 5, (0, 2)),
        ((3, 12), 15, (0, 4)),
        ((3, 13), 15, (0, 0)),
        ((3, 14), 0, (0, 0)),
    ],
)
def test_function_creation_operands(runtime, version, flags, expected):
    runtime(version)
    assert pycompat.function_stack_layout(SimpleNamespace(arg=flags)) == expected


@pytest.mark.parametrize(
    "version,null_first",
    [
        ((3, 10), True),
        ((3, 11), True),
        ((3, 12), True),
        ((3, 13), False),
        ((3, 14), False),
    ],
)
def test_callable_pair_preserves_identity_and_stack_order(runtime, version, null_first):
    runtime(version)
    value, null = object(), object()
    assert pycompat.callable_stack_pair(value, null) == (
        (null, value) if null_first else (value, null)
    )


@pytest.mark.parametrize("version", [(3, 10), (3, 11), (3, 14)])
@pytest.mark.parametrize(
    "previous_op,op",
    [
        ("DICT_MERGE", "CALL_FUNCTION_EX"),
        ("GET_ITER", "CALL_FUNCTION"),
        ("GET_ITER", "FOR_ITER"),
    ],
)
def test_predicted_instruction_offsets(runtime, version, previous_op, op):
    runtime(version)
    previous = SimpleNamespace(opname=previous_op, offset=10)
    instruction = SimpleNamespace(opname=op, offset=12)
    assert pycompat.predicted_instruction_offset(instruction, previous) == (
        10 if version < (3, 11) else None
    )


def test_prediction_requires_a_matching_preceding_opcode(runtime):
    runtime((3, 10))
    instruction = SimpleNamespace(opname="CALL_FUNCTION_EX", offset=12)
    assert pycompat.predicted_instruction_offset(instruction, None) is None
    assert pycompat.predicted_instruction_offset(
        instruction, SimpleNamespace(opname="LOAD_CONST", offset=10)
    ) is None


@pytest.mark.parametrize(
    "fields,expected",
    [
        ({"starts_line": 7}, 7),
        ({"starts_line": None}, 3),
        ({"starts_line": True, "line_number": 7}, 7),
        ({"starts_line": False, "line_number": 7}, 3),
    ],
)
def test_instruction_line_normalization(fields, expected):
    assert pycompat.instruction_line(SimpleNamespace(**fields), 3) == expected


def test_comprehension_inlining_capability():
    assert pycompat.COMPREHENSIONS_INLINED == (sys.version_info >= (3, 12))


@pytest.mark.parametrize(
    "version,op,depth",
    [
        ((3, 10), "YIELD_FROM", 2),
        ((3, 14), "FOR_ITER", 1),
        ((3, 14), "SEND", 2),
        ((3, 15), "FOR_ITER", 2),
        ((3, 15), "SEND", 3),
    ],
)
def test_iterator_stack_depth(runtime, version, op, depth):
    runtime(version)
    assert pycompat.iterator_stack_depth(SimpleNamespace(opname=op)) == depth


def test_jump_stack_layout():
    code = compile("result = a if condition else b\nother()", "<jumps>", "exec")
    jumps = [
        (instruction, pycompat.jump_stack_layout(instruction))
        for instruction in dis.get_instructions(code)
        if instruction.opname.startswith(("JUMP", "POP_JUMP"))
    ]
    assert jumps
    for instruction, layout in jumps:
        assert layout.target == instruction.argval
        if "IF" in instruction.opname:
            assert layout.taken_effect == layout.fallthrough_effect == -1
        else:
            assert layout.taken_effect == 0
            assert layout.fallthrough_effect is None
    assert pycompat.jump_stack_layout(SimpleNamespace(opname="CALL")) is None
