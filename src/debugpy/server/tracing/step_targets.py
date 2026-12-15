# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Discover call sites without executing or resolving user expressions.

This module owns source matching, target construction and call-path assembly.
Python-version differences in bytecode operands, predicted instruction offsets
and comprehension layout are normalized by ``pycompat``.
"""

from __future__ import annotations

import ast
import dis
import io
import linecache
import tokenize
from dataclasses import dataclass, field
from inspect import CO_COROUTINE
from types import CodeType, FrameType

from debugpy.common import log
from debugpy.server import new_dap_id
from debugpy.server.tracing import pycompat


@dataclass
class CallSite:
    code: CodeType
    offset: int
    # The next visible instruction, including any intervening inline caches.
    end_offset: int
    # Older interpreters can leave f_lasti at an opcode that predicts this call.
    start_offset: int | None = None

    def contains(self, offset: int) -> bool:
        start = self.offset if self.start_offset is None else self.start_offset
        return start <= offset < self.end_offset


@dataclass
class StepInTarget:
    id: int
    label: str
    line: int
    column: int | None = None
    end_line: int | None = None
    end_column: int | None = None
    offset: int = 0
    code: CodeType | None = None
    path: tuple[CallSite, ...] = ()
    resume_offsets: tuple[int, ...] = ()
    alternate_paths: tuple[tuple[CallSite, ...], ...] = ()


_COMPREHENSIONS = {"<listcomp>", "<setcomp>", "<dictcomp>", "<genexpr>"}
_COMP_NODES = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _position(node):
    return node.lineno, node.end_lineno, node.col_offset, node.end_col_offset


def _callable_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _callable_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    if isinstance(node, ast.Lambda):
        return "<lambda>"
    if isinstance(node, ast.Call):
        name = _callable_name(node.func)
        return f"{name}()" if name else None
    return None


class _EvaluationOrder(ast.NodeVisitor):
    """Calls in one code object's evaluation order, for pre-PEP-657 bytecode."""

    def __init__(self, scope):
        self.nodes = []
        if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for statement in scope.body:
                self.visit(statement)
        elif isinstance(scope, ast.Lambda):
            self.visit(scope.body)
        elif isinstance(scope, _COMP_NODES):
            self._comprehension_body(scope)
        else:
            self.visit(scope)

    def visit_Call(self, node):
        self.visit(node.func)
        for argument in node.args:
            self.visit(argument)
        for keyword in node.keywords:
            self.visit(keyword.value)
        self.nodes.append(node)

    def visit_Lambda(self, node):
        self.visit(node.args)

    def visit_FunctionDef(self, node):
        for decorator in node.decorator_list:
            self.visit(decorator)
        self.visit(node.args)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        for decorator in node.decorator_list:
            self.visit(decorator)
        for base in node.bases:
            self.visit(base)
        for keyword in node.keywords:
            self.visit(keyword.value)

    def visit_Dict(self, node):
        for key, value in zip(node.keys, node.values):
            if key is not None:
                self.visit(key)
            self.visit(value)

    def visit_Assign(self, node):
        self.visit(node.value)
        for target in node.targets:
            self.visit(target)

    def visit_ListComp(self, node):
        self.visit(node.generators[0].iter)
        if pycompat.COMPREHENSIONS_INLINED and not isinstance(node, ast.GeneratorExp):
            self._comprehension_body(node)
        else:
            self.nodes.append(node)

    visit_SetComp = visit_ListComp
    visit_DictComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp

    def _comprehension_body(self, node):
        for index, generator in enumerate(node.generators):
            if index:
                self.visit(generator.iter)
            self.visit(generator.target)
            for condition in generator.ifs:
                self.visit(condition)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)


class _Source:
    def __init__(self, filename):
        self.lines = linecache.getlines(filename)
        self.tree = None
        self.nodes = {}
        if self.lines:
            try:
                self.tree = ast.parse("".join(self.lines), filename)
            except SyntaxError:
                # The source may have changed since this code was compiled.
                log.debug("Cannot parse step-in target source: {0}", filename)
                self.lines = []
            else:
                self.nodes = {
                    _position(node): node
                    for node in ast.walk(self.tree)
                    if isinstance(node, (ast.Call,) + _COMP_NODES)
                }

    def scope(self, code):
        if self.tree is None or code.co_name == "<module>":
            return self.tree
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                first_line = min(
                    [node.lineno] + [item.lineno for item in node.decorator_list]
                )
                if (
                    node.name == code.co_name
                    and first_line <= code.co_firstlineno <= node.lineno
                ):
                    return node
            elif isinstance(node, (ast.Lambda,) + _COMP_NODES):
                name = {
                    ast.Lambda: "<lambda>",
                    ast.ListComp: "<listcomp>",
                    ast.SetComp: "<setcomp>",
                    ast.DictComp: "<dictcomp>",
                    ast.GeneratorExp: "<genexpr>",
                }[type(node)]
                if name == code.co_name and node.lineno == code.co_firstlineno:
                    return node
        return None

    def text(self, position):
        line, end_line, column, end_column = position
        if (
            line is None
            or end_line is None
            or column is None
            or end_column is None
            or not 1 <= line <= end_line <= len(self.lines)
        ):
            return None
        pieces = [item.encode("utf-8") for item in self.lines[line - 1 : end_line]]
        if column > len(pieces[0]) or end_column > len(pieces[-1]):
            return None
        pieces[-1] = pieces[-1][:end_column]
        pieces[0] = pieces[0][column:]
        try:
            text = b"".join(pieces).decode("utf-8")
        except UnicodeDecodeError:
            log.debug("Step-in target positions no longer match source text")
            return None
        if "#" in text:
            lines = text.splitlines(keepends=True)
            try:
                comments = [
                    token
                    for token in tokenize.generate_tokens(io.StringIO(text).readline)
                    if token.type == tokenize.COMMENT
                ]
            except (tokenize.TokenError, IndentationError):
                log.debug("Step-in target text no longer matches a complete expression")
            else:
                for token in comments:
                    row, column = token.start
                    lines[row - 1] = lines[row - 1][:column] + "\n"
                text = "".join(lines)
        return " ".join(text.split()) or None

    def column(self, line, byte_column):
        if byte_column is None or line is None or not 1 <= line <= len(self.lines):
            return None
        encoded = self.lines[line - 1].encode("utf-8")
        if byte_column > len(encoded):
            return None
        try:
            prefix = encoded[:byte_column].decode("utf-8")
        except UnicodeDecodeError:
            log.debug("Step-in target column no longer matches source text")
            return None
        return len(prefix.encode("utf-16-le")) // 2 + 1


@dataclass
class _Value:
    name: str | None = None
    code: CodeType | None = None
    call: _Call | None = None


_UNKNOWN = _Value()
_NULL = _Value()


@dataclass
class _Call:
    site: CallSite
    position: tuple
    callee: _Value
    node: ast.AST | None = None
    resume_offsets: list[int] = field(default_factory=list)
    consumers: list[CallSite] = field(default_factory=list)


def _take(stack, count):
    if not count:
        return []
    values = [_UNKNOWN] * max(0, count - len(stack)) + stack[-count:]
    del stack[-count:]
    return values


def _effect(instruction):
    if instruction.arg is None:
        return dis.stack_effect(instruction.opcode)
    return dis.stack_effect(instruction.opcode, instruction.arg)


def _merge_stacks(first, second):
    if len(first) != len(second):
        return []
    return [left if left is right else _UNKNOWN for left, right in zip(first, second)]


def _apply_effect(stack, effect):
    if effect < 0:
        _take(stack, -effect)
    elif effect > 0:
        stack.extend([_UNKNOWN] * effect)


def _analyze(code, source, scope):
    """Track callable stack slots and direct result consumers, not user values.

    Unmodelled operations discard provenance conservatively. This is deliberately
    not a Python evaluator: no globals, descriptors or user objects are inspected.
    """
    instructions = list(dis.get_instructions(code))
    calls = []
    stack = []
    branch_stacks = {}
    falls_through = True
    current_line = code.co_firstlineno
    for index, instruction in enumerate(instructions):
        op = instruction.opname
        current_line = pycompat.instruction_line(instruction, current_line)
        end_offset = (
            instructions[index + 1].offset
            if index + 1 < len(instructions)
            else len(code.co_code)
        )
        site = CallSite(
            code,
            instruction.offset,
            end_offset,
            start_offset=pycompat.predicted_instruction_offset(
                instruction, instructions[index - 1] if index else None
            ),
        )
        incoming = branch_stacks.pop(instruction.offset, None)
        if incoming is not None:
            stack = _merge_stacks(stack, incoming) if falls_through else incoming
        elif instruction.is_jump_target and op not in ("FOR_ITER", "SEND"):
            stack.clear()
        falls_through = True

        jump_layout = pycompat.jump_stack_layout(instruction)
        if jump_layout is not None:
            if jump_layout.target > instruction.offset:
                taken_stack = stack.copy()
                _apply_effect(taken_stack, jump_layout.taken_effect)
                previous = branch_stacks.get(jump_layout.target)
                branch_stacks[jump_layout.target] = (
                    taken_stack
                    if previous is None
                    else _merge_stacks(previous, taken_stack)
                )
            falls_through = jump_layout.fallthrough_effect is not None
            if falls_through:
                _apply_effect(stack, jump_layout.fallthrough_effect)
            else:
                stack.clear()
            continue

        call_layout = pycompat.call_stack_layout(instruction)
        if call_layout is not None:
            _take(stack, call_layout.keyword_names_count)
            arguments = _take(stack, call_layout.argument_count)
            if call_layout.callable_count == 1:
                callee = _take(stack, 1)[0]
            else:
                first, second = _take(stack, 2)
                # Comprehension functions receive their iterator in the implicit
                # receiver slot, including in the old NULL/callable convention.
                if first.code is not None and first.code.co_name in _COMPREHENSIONS:
                    callee = first
                    arguments.insert(0, second)
                else:
                    callee = second if first is _NULL else first
            call = _Call(
                site, pycompat.instruction_positions(instruction, current_line), callee
            )
            calls.append(call)
            for argument in arguments:
                if argument.call is not None:
                    argument.call.consumers.append(site)
            stack.append(
                _Value(name=f"{callee.name}()" if callee.name else None, call=call)
            )
        elif op == "PUSH_NULL":
            stack.append(_NULL)
        elif op == "LOAD_CONST":
            value = instruction.argval
            stack.append(
                _Value(code=value) if isinstance(value, CodeType) else _UNKNOWN
            )
        elif op == "MAKE_FUNCTION":
            function_layout = pycompat.function_stack_layout(instruction)
            _take(stack, function_layout.qualname_count)
            value = _take(stack, 1)[0]
            _take(stack, function_layout.attribute_count)
            stack.append(
                _Value(
                    name=value.code.co_name if value.code is not None else None,
                    code=value.code,
                )
            )
        elif op == "SET_FUNCTION_ATTRIBUTE":
            function = _take(stack, 1)[0]
            _take(stack, 1)
            stack.append(function)
        elif op in ("LOAD_ATTR", "LOAD_METHOD"):
            base = _take(stack, 1)[0]
            name = str(instruction.argval)
            value = _Value(name=f"{base.name}.{name}" if base.name else name)
            if _effect(instruction) == 1:
                stack.extend(pycompat.callable_stack_pair(value, _NULL))
            else:
                stack.append(value)
        elif op.startswith(
            (
                "LOAD_FAST",
                "LOAD_GLOBAL",
                "LOAD_NAME",
                "LOAD_DEREF",
                "LOAD_CLASSDEREF",
                "LOAD_CLOSURE",
            )
        ):
            if isinstance(instruction.argval, tuple):
                stack.extend(_Value(name=name) for name in instruction.argval)
            else:
                value = _Value(name=str(instruction.argval))
                if _effect(instruction) == 2:
                    stack.extend(pycompat.callable_stack_pair(value, _NULL))
                else:
                    stack.append(value)
        elif op == "STORE_FAST_LOAD_FAST":
            _take(stack, 1)
            stack.append(_Value(name=instruction.argval[1]))
        elif op in ("GET_ITER", "GET_YIELD_FROM_ITER", "GET_AWAITABLE"):
            _apply_effect(stack, _effect(instruction))
        elif op in ("FOR_ITER", "SEND", "YIELD_FROM"):
            position = -pycompat.iterator_stack_depth(instruction)
            value = stack[position] if len(stack) >= -position else _UNKNOWN
            if value.call is not None:
                value.call.resume_offsets.extend(
                    range(
                        site.offset if site.start_offset is None else site.start_offset,
                        end_offset,
                        2,
                    )
                )
                value.call.consumers.append(site)
            if op == "FOR_ITER":
                stack.append(_UNKNOWN)
        elif op in ("PRECALL", "KW_NAMES", "RESUME", "NOP", "NOT_TAKEN", "EXTENDED_ARG"):
            pass
        elif op in ("COPY", "DUP_TOP"):
            depth = instruction.arg if op == "COPY" else 1
            stack.append(stack[-depth] if len(stack) >= depth else _UNKNOWN)
        elif op in ("SWAP", "ROT_TWO", "ROT_THREE", "ROT_FOUR"):
            depth = (
                instruction.arg
                if op == "SWAP"
                else {
                    "ROT_TWO": 2,
                    "ROT_THREE": 3,
                    "ROT_FOUR": 4,
                }[op]
            )
            if len(stack) >= depth:
                if op == "SWAP":
                    stack[-1], stack[-depth] = stack[-depth], stack[-1]
                else:
                    stack.insert(len(stack) - depth, stack.pop())
            else:
                stack.clear()
        elif op.startswith("STORE_") or op in (
            "POP_TOP",
            "POP_ITER",
            "LIST_APPEND",
            "SET_ADD",
            "MAP_ADD",
        ):
            _take(stack, max(0, -_effect(instruction)))
        elif op.startswith("BUILD_"):
            count = 1 - _effect(instruction)
            _take(stack, max(0, count))
            stack.append(_UNKNOWN)
        elif op.startswith(("BINARY_", "COMPARE_", "IS_OP", "CONTAINS_OP")):
            _take(stack, 2)
            stack.append(_UNKNOWN)
        elif op.startswith("UNARY_"):
            _take(stack, 1)
            stack.append(_UNKNOWN)
        elif op in ("RETURN_VALUE", "RETURN_CONST", "RAISE_VARARGS", "RERAISE"):
            falls_through = False
            stack.clear()
        else:
            _apply_effect(stack, _effect(instruction))
            if stack:
                stack[-1] = _UNKNOWN

    legacy_nodes = _EvaluationOrder(scope).nodes if scope is not None else []
    legacy_calls = {}
    next_node = 0
    for call in calls:
        call.node = source.nodes.get(call.position)
        if call.position[2] is None:
            # Branch-local copies share the callable loaded before the branch.
            # Names alone cannot distinguish repeated calls on the same line.
            key = (id(call.callee), call.position[:2])
            previous = legacy_calls.get(key)
            if previous is not None:
                call.node, call.position = previous.node, previous.position
                continue
            if call.callee is not _UNKNOWN and call.callee is not _NULL:
                legacy_calls[key] = call
            for index in range(next_node, len(legacy_nodes)):
                node = legacy_nodes[index]
                name = _callable_name(node.func) if isinstance(node, ast.Call) else None
                line = call.position[0]
                if (
                    line is not None
                    and node.lineno <= line <= node.end_lineno
                    and (name is None or call.callee.name in (None, name))
                ):
                    call.node = node
                    call.position = _position(node)
                    next_node = index + 1
                    break
    return calls


def get_step_in_targets(frame: FrameType, line: int) -> list[StepInTarget]:
    """Return unconsumed calls in the expression at ``line``.

    Columns are one-based UTF-16 code units, not CPython's UTF-8 byte offsets.
    Calls in separate comprehension frames carry their complete call-site path.
    Lambda and function bodies are not visited just because they share a line.
    """
    source = _Source(frame.f_code.co_filename)
    ranges = [(line, line)]
    if source.tree is not None:
        ranges.extend(
            (node.lineno, node.end_lineno)
            for node in ast.walk(source.tree)
            if isinstance(node, ast.expr) and node.lineno <= line <= node.end_lineno
        )
    targets = []
    targets_by_position = {}
    # Keep symbolic callable identities stable across a nested code object's consumers.
    calls_by_code = {}

    def discover(code, path=(), scope=None):
        calls = calls_by_code.get(id(code))
        if calls is None:
            calls = _analyze(
                code, source, scope if scope is not None else source.scope(code)
            )
            calls_by_code[id(code)] = calls
        local_ranges = ranges + [
            (call.position[0], call.position[1])
            for call in calls
            if call.position[0] is not None
            and call.position[1] is not None
            and call.position[0] <= line <= call.position[1]
        ]
        for call in calls:
            start, end, column, end_column = call.position
            if start is None or not any(
                low <= start <= high or start <= low <= (end or start)
                for low, high in local_ranges
            ):
                continue
            nested = call.callee.code
            if nested is not None and nested.co_name in _COMPREHENSIONS:
                sites = (
                    call.consumers
                    if (nested.co_name == "<genexpr>" or nested.co_flags & CO_COROUTINE)
                    else [call.site]
                )
                for site in sites:
                    if not path and site.offset <= frame.f_lasti:
                        continue
                    discover(nested, path + (site,), call.node)
                continue
            if not path and call.site.offset <= frame.f_lasti:
                continue
            call_path = path + (call.site,)
            if all(value is not None for value in call.position):
                key = (id(code), call.position)
            elif call.callee is not _UNKNOWN and call.callee is not _NULL:
                key = (id(code), call.position, id(call.callee))
            else:
                key = None
            previous = targets_by_position.get(key) if key is not None else None
            if previous is not None:
                # Optimizers can duplicate one source call into several branches.
                # Text alone is not identity: repeated calls have distinct spans.
                if (
                    call_path != previous.path
                    and call_path not in previous.alternate_paths
                ):
                    previous.alternate_paths += (call_path,)
                previous.resume_offsets = tuple(
                    dict.fromkeys(previous.resume_offsets + tuple(call.resume_offsets))
                )
                continue
            label = source.text(call.position)
            if label is None:
                label = call.callee.name or f"call at offset {call.site.offset}"
            target = StepInTarget(
                id=new_dap_id(),
                label=label,
                line=start,
                column=source.column(start, column),
                end_line=end,
                end_column=source.column(end, end_column),
                offset=call.site.offset,
                code=code,
                path=call_path,
                resume_offsets=tuple(call.resume_offsets),
            )
            targets.append(target)
            if key is not None:
                targets_by_position[key] = target

    discover(frame.f_code)
    return targets
