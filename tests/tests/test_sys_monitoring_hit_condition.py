import sys

import pytest


@pytest.mark.parametrize(
    "hit_condition, counts, expected",
    [
        pytest.param(
            "5",
            [1, 2, 3, 4, 5, 6],
            [False, False, False, False, True, False],
            id="default-equals",
        ),
        pytest.param(
            "==5",
            [1, 2, 3, 4, 5, 6],
            [False, False, False, False, True, False],
            id="explicit-equals",
        ),
        pytest.param(
            ">5",
            [1, 2, 3, 4, 5, 6],
            [False, False, False, False, False, True],
            id="greater-than",
        ),
        pytest.param(
            ">=5",
            [1, 2, 3, 4, 5, 6],
            [False, False, False, False, True, True],
            id="greater-equal",
        ),
        pytest.param(
            "<5",
            [1, 2, 3, 4, 5, 6],
            [True, True, True, True, False, False],
            id="less-than",
        ),
        pytest.param(
            "<=5",
            [1, 2, 3, 4, 5, 6],
            [True, True, True, True, True, False],
            id="less-equal",
        ),
        pytest.param(
            "%3",
            [1, 2, 3, 4, 5, 6],
            [False, False, True, False, False, True],
            id="modulo-three",
        ),
        pytest.param(
            "%1",
            [1, 2, 3, 4, 5, 6],
            [True, True, True, True, True, True],
            id="modulo-one",
        ),
        pytest.param(
            "<1",
            [1, 2, 3, 4, 5, 6],
            [False, False, False, False, False, False],
            id="less-than-one",
        ),
        pytest.param(
            "999",
            [998, 999, 1000],
            [False, True, False],
            id="large-count-equality",
        ),
        pytest.param(
            " >=   5 ",
            [4, 5, 6],
            [False, True, True],
            id="whitespace-normalization",
        ),
        pytest.param(
            "9223372036854775807",
            [9223372036854775806, 9223372036854775807, 9223372036854775808],
            [False, True, False],
            id="very-large-count",
        ),
    ],
)
def test_hit_condition_parsing_and_evaluation(hit_condition, counts, expected):
    if sys.version_info < (3, 12):
        pytest.skip("sys.monitoring tracer requires Python 3.12+")

    from debugpy.server.tracing import HitCondition

    hc = HitCondition(1, hit_condition)
    actual = [hc.test(i) for i in counts]
    assert actual == expected


@pytest.mark.parametrize(
    "hit_condition",
    [
        pytest.param("", id="empty"),
        pytest.param("foo", id="nonnumeric"),
        pytest.param("==", id="missing-count"),
        pytest.param("-1", id="negative-count"),
        pytest.param("0", id="zero-count"),
        pytest.param("%-1", id="modulo-negative"),
        pytest.param("%0", id="modulo-zero"),
        pytest.param(">= 0", id="zero-with-whitespace"),
    ],
)
def test_hit_condition_rejects_invalid_inputs(hit_condition):
    if sys.version_info < (3, 12):
        pytest.skip("sys.monitoring tracer requires Python 3.12+")

    from debugpy.server.tracing import HitCondition

    with pytest.raises(SyntaxError):
        HitCondition(1, hit_condition)
