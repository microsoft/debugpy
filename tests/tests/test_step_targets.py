# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Call discovery uses compiled bytecode, never execution of the expressions."""

import asyncio
import dis
import linecache
import sys
from types import CodeType, SimpleNamespace

import pytest

from debugpy.server.tracing import pycompat
from debugpy.server.tracing.step_targets import get_step_in_targets
from debugpy.server.tracing.stepping import StepIn


@pytest.fixture
def compiled(monkeypatch):
    def make(source, *, name=None, available=True, lasti=-1):
        filename = "<step-targets-test>"
        code = compile(source, filename, "exec")
        if name is not None:
            code = next(
                item
                for item in code.co_consts
                if isinstance(item, CodeType) and item.co_name == name
            )
        lines = source.splitlines(keepends=True)
        monkeypatch.setitem(
            linecache.cache,
            filename,
            (len(source), None, lines if available else [], filename),
        )
        return SimpleNamespace(f_code=code, f_lasti=lasti)

    return make


def labels(targets):
    return [target.label for target in targets]


@pytest.mark.parametrize("expression", ["selected(*args)", "selected(*args, **kwargs)"])
def test_real_starargs_caller_instruction_matches_target(compiled, expression):
    source = (
        "def origin():\n"
        "    args, kwargs = (1,), {'extra': 2}\n"
        "    prepare(sys._getframe(), 4)\n"
        f"    {expression}\n"
    )
    frame = compiled(source)
    steps, observed = [], []

    def prepare(origin, line):
        (target,) = get_step_in_targets(origin, line)
        steps.append(StepIn(origin, origin.f_lineno, target))

    def selected(*args, **kwargs):
        current = sys._getframe()
        observed.append((current.f_back.f_lasti, steps[0].is_complete(current)))

    namespace = {"sys": sys, "prepare": prepare, "selected": selected}
    exec(frame.f_code, namespace)
    namespace["origin"]()
    assert observed[0][1], (observed, steps[0].target)


def test_real_async_comprehension_resume_matches_target(compiled):
    source = (
        "async def origin():\n"
        "    prepare(sys._getframe(), 3)\n"
        "    return [await selected(value) async for value in values()]\n"
    )
    frame = compiled(source)
    steps, observed = [], []

    def prepare(origin, line):
        target = next(
            item
            for item in get_step_in_targets(origin, line)
            if item.label == "selected(value)"
        )
        steps.append(StepIn(origin, origin.f_lineno, target))

    async def values():
        await asyncio.sleep(0)
        yield 7

    async def selected(value):
        current = sys._getframe()
        observed.append((current.f_back.f_lasti, steps[0].is_complete(current)))
        return value

    namespace = {"sys": sys, "prepare": prepare, "selected": selected, "values": values}
    exec(frame.f_code, namespace)
    asyncio.run(namespace["origin"]())
    assert observed[0][1], (observed, steps[0].target)


@pytest.mark.parametrize(
    "expression",
    [
        "[selected(value) for value in (7,)]",
        "{selected(value) for value in (7,)}",
        "{value: selected(value) for value in (7,)}",
        "[[selected(value) for value in row] for row in ((7,),)]",
        "list(selected(value) for value in (7,))",
    ],
)
def test_real_comprehension_caller_path_matches_target(compiled, expression):
    frame = compiled(
        f"def origin():\n    prepare(sys._getframe(), 3)\n    return {expression}\n"
    )
    steps, observed = [], []

    def prepare(origin, line):
        target = next(
            item
            for item in get_step_in_targets(origin, line)
            if item.label == "selected(value)"
        )
        steps.append(StepIn(origin, origin.f_lineno, target))

    def selected(value):
        observed.append(steps[0].is_complete(sys._getframe()))
        return value

    namespace = {"sys": sys, "prepare": prepare, "selected": selected}
    exec(frame.f_code, namespace)
    namespace["origin"]()
    assert observed == [True], steps[0].target


def test_all_calls_and_unique_ids(compiled):
    frame = compiled("; ".join(f"f({i})" for i in range(24)))
    first = get_step_in_targets(frame, 1)
    second = get_step_in_targets(frame, 1)
    assert len(first) == 24
    assert len({target.id for target in first + second}) == 48
    assert labels(first) == [f"f({i})" for i in range(24)]


def test_utf8_positions_become_one_based_utf16_columns(compiled):
    source = "\u00e9 = '\U0001f600'; r\u00e9sultat = appel(\u00e9)\n"
    (target,) = get_step_in_targets(compiled(source), 1)
    prefix = source[: source.index("appel")]
    assert target.label == "appel(\u00e9)"
    assert target.column == len(prefix.encode("utf-16-le")) // 2 + 1
    assert target.end_column == len(source.rstrip().encode("utf-16-le")) // 2 + 1


def test_multiline_expression_includes_arguments_and_normalizes_labels(compiled):
    source = "result = outer(\n    first(),\n    second(\n        value\n    ),\n)\nother()\n"
    targets = get_step_in_targets(compiled(source), 1)
    assert labels(targets) == [
        "first()",
        "second( value )",
        "outer( first(), second( value ), )",
    ]
    assert targets[-1].line == 1
    assert targets[-1].end_line == 6
    assert targets[-1].column == 10
    assert targets[-1].end_column == 2


def test_multiline_labels_omit_comments_but_preserve_hash_in_strings(compiled):
    source = "outer(  # explanation\n    inner('#not a comment'),  # argument\n)\n"
    assert labels(get_step_in_targets(compiled(source), 1)) == [
        "inner('#not a comment')",
        "outer( inner('#not a comment'), )",
    ]


@pytest.mark.parametrize("within_cache", [False, True])
def test_consumed_calls_are_not_offered(compiled, within_cache):
    frame = compiled("outer(first(), second())")
    targets = get_step_in_targets(frame, 1)
    first = targets[0]
    frame.f_lasti = first.path[-1].end_offset - 1 if within_cache else first.offset
    assert labels(get_step_in_targets(frame, 1)) == [
        "second()",
        "outer(first(), second())",
    ]


def test_callsite_spans_inline_caches(compiled):
    frame = compiled("first(); second()")
    instructions = list(dis.get_instructions(frame.f_code))
    for target in get_step_in_targets(frame, 1):
        index = next(
            i for i, item in enumerate(instructions) if item.offset == target.offset
        )
        (site,) = target.path
        assert site.code is frame.f_code
        assert site.offset == target.offset
        assert site.end_offset == instructions[index + 1].offset
        assert target.code is frame.f_code


@pytest.mark.parametrize(
    "expression, expected",
    [
        ("function(argument)", ["function"]),
        ("outer(inner(value), other)", ["inner", "outer"]),
        ("obj.method(argument)", ["obj.method"]),
        ("factory()(argument)", ["factory", "factory()"]),
        ("function(*arguments, **keywords)", ["function"]),
        ("function(value=argument)", ["function"]),
        ("outer(left + right, inner(argument))", ["inner", "outer"]),
    ],
)
def test_missing_source_finds_callable_not_argument(compiled, expression, expected):
    targets = get_step_in_targets(compiled(expression, available=False), 1)
    assert labels(targets) == expected
    assert all(
        target.column is None and target.end_column is None for target in targets
    )


def test_legacy_positions_use_source_evaluation_order(compiled, monkeypatch):
    monkeypatch.setattr(
        pycompat,
        "instruction_positions",
        lambda instruction, line: (line, line, None, None),
    )
    targets = get_step_in_targets(compiled("outer(inner(arg), obj.method(other))"), 1)
    assert labels(targets) == [
        "inner(arg)",
        "obj.method(other)",
        "outer(inner(arg), obj.method(other))",
    ]
    assert [target.column for target in targets] == [7, 19, 1]


def test_legacy_source_unavailable_uses_callable_stack(compiled, monkeypatch):
    monkeypatch.setattr(
        pycompat,
        "instruction_positions",
        lambda instruction, line: (line, line, None, None),
    )
    targets = get_step_in_targets(
        compiled("outer(inner(arg), obj.method(other))", available=False), 1
    )
    assert labels(targets) == ["inner", "obj.method", "outer"]


def test_lambda_body_not_exposed_but_invocation_is(compiled):
    targets = get_step_in_targets(
        compiled("stored = lambda: hidden(); result = (lambda: body())()"), 1
    )
    assert labels(targets) == ["(lambda: body())()"]
    assert all(len(target.path) == 1 for target in targets)


def test_comprehension_calls_and_paths(compiled):
    frame = compiled("result = [transform(x) for x in source() if keep(x)]")
    targets = get_step_in_targets(frame, 1)
    assert labels(targets) == ["source()", "keep(x)", "transform(x)"]
    for target in targets[1:]:
        if sys.version_info < (3, 12):
            assert len(target.path) == 2
            assert target.code.co_name == "<listcomp>"
        else:
            assert len(target.path) == 1
            assert target.code is frame.f_code
        assert target.path[-1].code is target.code


def test_nested_comprehensions(compiled):
    frame = compiled("result = [[f(x, y) for y in values(x)] for x in source()]")
    targets = get_step_in_targets(frame, 1)
    assert labels(targets) == ["source()", "values(x)", "f(x, y)"]
    assert len(targets[-1].path) == (3 if sys.version_info < (3, 12) else 1)


def test_genexpr_calls_use_consumption_not_creation_site(compiled):
    frame = compiled("result = list(transform(x) for x in source())")
    targets = get_step_in_targets(frame, 1)
    assert set(labels(targets)) == {
        "source()",
        "transform(x)",
        "list(transform(x) for x in source())",
    }
    nested = next(target for target in targets if target.label == "transform(x)")
    outer = next(target for target in targets if target.label.startswith("list("))
    consumption_offsets = {outer.offset} | {
        instruction.offset
        for instruction in dis.get_instructions(frame.f_code)
        if instruction.opname == "FOR_ITER"
    }
    assert {
        path[0].offset for path in (nested.path,) + nested.alternate_paths
    } == consumption_offsets
    assert nested.code.co_name == "<genexpr>"
    assert len(nested.path) == 2


@pytest.mark.parametrize("shadow_builtin", [False, True])
def test_real_generator_consumer_optimized_and_call_paths(compiled, shadow_builtin):
    frame = compiled(
        "def origin():\n"
        "    prepare(sys._getframe(), 3)\n"
        "    return list(selected(value) for value in (7,))\n"
    )
    steps, observed = [], []

    def prepare(origin, line):
        target = next(
            item
            for item in get_step_in_targets(origin, line)
            if item.label == "selected(value)"
        )
        steps.append(StepIn(origin, origin.f_lineno, target))

    def selected(value):
        observed.append(steps[0].is_complete(sys._getframe()))
        return value

    namespace = {"sys": sys, "prepare": prepare, "selected": selected}
    if shadow_builtin:
        namespace["list"] = lambda values: [value for value in values]
    exec(frame.f_code, namespace)
    assert namespace["origin"]() == [7]
    assert observed == [True], steps[0].target


def test_unconsumed_genexpr_body_is_not_offered(compiled):
    targets = get_step_in_targets(compiled("result = (hidden(x) for x in source())"), 1)
    assert labels(targets) == ["source()"]


def test_direct_await_only_resumes_outer_call(compiled):
    frame = compiled(
        "async def caller():\n    return await outer(inner())\n", name="caller"
    )
    inner, outer = get_step_in_targets(frame, 2)
    assert inner.label == "inner()"
    assert not inner.resume_offsets
    assert outer.resume_offsets
    assert all(
        dis.opname[frame.f_code.co_code[offset]] in ("SEND", "YIELD_FROM", "CACHE")
        for offset in outer.resume_offsets
    )


def test_direct_iteration_records_for_iter_only(compiled):
    frame = compiled("for item in generator():\n    consume(item)\n")
    (target,) = get_step_in_targets(frame, 1)
    assert target.label == "generator()"
    assert target.resume_offsets
    assert all(
        dis.opname[frame.f_code.co_code[offset]] in ("GET_ITER", "FOR_ITER", "CACHE")
        for offset in target.resume_offsets
    )


def test_generator_argument_does_not_alias_outer_call(compiled):
    inner, outer = get_step_in_targets(compiled("list(generator())"), 1)
    assert inner.label == "generator()"
    assert outer.label == "list(generator())"
    assert not inner.resume_offsets
    assert inner.path != outer.path


def test_legacy_multiline_call_positions(compiled, monkeypatch):
    monkeypatch.setattr(
        pycompat,
        "instruction_positions",
        lambda instruction, line: (line, line, None, None),
    )
    frame = compiled("result = outer(\n    inner(argument),\n    other,\n)\n")
    inner, outer = get_step_in_targets(frame, 1)
    assert labels([inner, outer]) == [
        "inner(argument)",
        "outer( inner(argument), other, )",
    ]
    assert inner.line == 2
    assert outer.line == 1
    assert outer.end_line == 4


@pytest.mark.parametrize("available", [True, False])
def test_sourceless_function_fast_locals(compiled, available):
    frame = compiled(
        "def caller(function, argument, other):\n"
        "    return function(argument, key=other)\n",
        name="caller",
        available=available,
    )
    (target,) = get_step_in_targets(frame, 2)
    assert target.label == (
        "function(argument, key=other)" if available else "function"
    )


@pytest.mark.parametrize("available", [True, False])
def test_comprehension_source_optional(compiled, available):
    frame = compiled(
        "result = [transform(x) for x in source() if keep(x)]", available=available
    )
    assert labels(get_step_in_targets(frame, 1)) == (
        ["source()", "keep(x)", "transform(x)"]
        if available
        else ["source", "keep", "transform"]
    )


def test_nested_generator_expression_paths(compiled):
    frame = compiled("sum(sum(f(x, y) for y in values(x)) for x in source())")
    targets = get_step_in_targets(frame, 1)
    nested = next(target for target in targets if target.label == "f(x, y)")
    assert len(nested.path) == 3
    assert [site.code.co_name for site in nested.path] == [
        "<module>",
        "<genexpr>",
        "<genexpr>",
    ]


def test_generator_expression_iterated_directly(compiled):
    frame = compiled("for item in (transform(x) for x in source()):\n    pass\n")
    source, transform = get_step_in_targets(frame, 1)
    assert source.label == "source()"
    assert transform.label == "transform(x)"
    instructions = {item.offset: item for item in dis.get_instructions(frame.f_code)}
    assert instructions[transform.path[0].offset].opname == "FOR_ITER"


def test_asynchronous_comprehension_path(compiled):
    frame = compiled(
        "async def caller():\n"
        "    return [await transform(x) async for x in source()]\n",
        name="caller",
    )
    targets = get_step_in_targets(frame, 2)
    nested = next(target for target in targets if target.label == "transform(x)")
    assert nested.resume_offsets
    if sys.version_info < (3, 12):
        instructions = {
            item.offset: item for item in dis.get_instructions(frame.f_code)
        }
        assert instructions[nested.path[0].offset].opname in ("SEND", "YIELD_FROM")
    else:
        assert len(nested.path) == 1


def test_consumed_comprehension_not_offered_again(compiled):
    frame = compiled("result = [f(x) for x in values]; after()")
    targets = get_step_in_targets(frame, 1)
    nested = next(target for target in targets if target.label == "f(x)")
    frame.f_lasti = nested.path[0].end_offset - 1
    assert labels(get_step_in_targets(frame, 1)) == ["after()"]


def test_unrelated_lines_and_function_bodies_are_not_discovered(compiled):
    frame = compiled("first()\ndef later():\n    hidden()\nlast()\n")
    assert labels(get_step_in_targets(frame, 1)) == ["first()"]
    assert get_step_in_targets(frame, 2) == []
    assert get_step_in_targets(frame, 3) == []


def test_same_named_calls_have_distinct_call_sites(compiled):
    first, second = get_step_in_targets(compiled("function(); function()"), 1)
    assert first.label == second.label
    assert first.id != second.id
    assert first.offset != second.offset
    assert first.alternate_paths == second.alternate_paths == ()


@pytest.mark.parametrize("available", [True, False])
def test_branch_local_copies_of_source_call_share_one_target(compiled, available):
    frame = compiled("function(a if condition else b)", available=available)
    (target,) = get_step_in_targets(frame, 1)
    if available:
        assert target.label == "function(a if condition else b)"
    else:
        assert target.label == "function" or target.label.startswith("call at offset ")
    instructions = list(dis.get_instructions(frame.f_code))
    call_offsets = {
        item.offset for item in instructions if item.opname in ("CALL", "CALL_FUNCTION")
    }
    assert {
        path[-1].offset for path in (target.path,) + target.alternate_paths
    } == call_offsets
    assert target.offset == min(call_offsets)


@pytest.mark.parametrize(
    "expression,expected",
    [
        ("function(a if condition else b)", ["function"]),
        ("factory()(a if condition else b)", ["factory", "factory()"]),
        ("obj.method(a if condition else b)", ["obj.method"]),
        ("function(a if first else b if second else c)", ["function"]),
        ("function(a if first else b, c if second else d)", ["function"]),
        ("function(a if condition else b); function()", ["function", "function"]),
        (
            "function(a if first else b) + function(c if second else d)",
            ["function", "function"],
        ),
    ],
)
def test_legacy_branches_preserve_callable_identity(
    compiled, monkeypatch, expression, expected
):
    monkeypatch.setattr(
        pycompat,
        "instruction_positions",
        lambda instruction, line: (line, line, None, None),
    )
    targets = get_step_in_targets(compiled(expression, available=False), 1)
    assert labels(targets) == expected
    assert len({target.id for target in targets}) == len(targets)


@pytest.mark.parametrize("available", [True, False])
def test_nested_call_combines_branch_consumers(compiled, available):
    expression = "consumer((transform(x) for x in items), a if condition else b)"
    nested, outer = get_step_in_targets(compiled(expression, available=available), 1)
    assert labels([nested, outer]) == (
        ["transform(x)", expression] if available else ["transform", "consumer"]
    )
    assert {
        path[0].offset for path in (nested.path,) + nested.alternate_paths
    } == {path[0].offset for path in (outer.path,) + outer.alternate_paths}


def test_distinct_repeated_source_spans_are_not_merged(compiled):
    expression = "function(a if condition else b)"
    frame = compiled(f"{expression}; {expression}")
    first, second = get_step_in_targets(frame, 1)
    assert first.label == second.label == expression
    assert first.id != second.id
    assert first.column != second.column
    assert all(
        path[-1].offset < second.offset
        for path in (first.path,) + first.alternate_paths
    )


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires bytecode source spans")
def test_duplicate_await_calls_union_only_their_resume_offsets(compiled):
    frame = compiled(
        "async def caller():\n"
        "    try:\n"
        "        if condition: return value\n"
        "    finally:\n"
        "        await function()\n",
        name="caller",
    )
    (target,) = get_step_in_targets(frame, 5)
    instructions = list(dis.get_instructions(frame.f_code))
    calls = {item.offset for item in instructions if item.opname == "CALL"}
    sends = {
        offset
        for index, item in enumerate(instructions)
        if item.opname == "SEND"
        for offset in range(item.offset, instructions[index + 1].offset, 2)
    }
    assert {
        path[-1].offset for path in (target.path,) + target.alternate_paths
    } == calls
    assert set(target.resume_offsets) == sends


def test_consumed_branch_aliases_are_removed(compiled):
    frame = compiled("function(a if condition else b)")
    (target,) = get_step_in_targets(frame, 1)
    paths = (target.path,) + target.alternate_paths
    frame.f_lasti = paths[0][-1].offset
    remaining = get_step_in_targets(frame, 1)
    if len(paths) == 1:
        assert remaining == []
    else:
        (target,) = remaining
        assert {
            path[-1].offset for path in (target.path,) + target.alternate_paths
        } == {path[-1].offset for path in paths[1:]}


def test_invalid_changed_source_still_discovers_calls(compiled, monkeypatch):
    frame = compiled("function(argument)")
    monkeypatch.setitem(
        linecache.cache,
        frame.f_code.co_filename,
        (1, None, ["(\n"], frame.f_code.co_filename),
    )
    (target,) = get_step_in_targets(frame, 1)
    assert target.label == "function"
    assert target.column is None
