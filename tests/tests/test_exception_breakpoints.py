# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import io
import itertools
import json

import pytest

from debugpy.common import messaging
from debugpy.server.adapters._breakpoints import _BreakpointsHandlers
from debugpy.server.tracing import ExceptionBreakMode, tracer as global_tracer
from debugpy.server.tracing.decisions import resolve_exception_break_mode


@pytest.fixture
def exception_breakpoints():
    adapter = _BreakpointsHandlers()
    tracer = adapter._execution = type(global_tracer)()
    data = io.BytesIO()
    channel = messaging.JsonMessageChannel(
        messaging.JsonIOStream(data, data, "exception-breakpoints"), adapter
    )

    def configure(arguments):
        request = messaging.Request(channel, 1, "setExceptionBreakpoints", None)
        request.arguments = json.loads(
            json.dumps(arguments),
            object_hook=lambda obj: messaging.MessageDict(request, obj),
        )
        response = adapter.setExceptionBreakpoints_request(request)
        assert "breakpoints" in response
        return response["breakpoints"]

    yield tracer, configure
    channel.close()


@pytest.mark.parametrize(
    "filters",
    [[], ["raised", "raised"]]
    + list(itertools.permutations(["raised", "uncaught", "userUnhandled"])),
)
def test_filter_verification_preserves_order_and_duplicates(
    exception_breakpoints, filters
):
    tracer, configure = exception_breakpoints
    results = configure({"filters": list(filters)})

    assert len(results) == len(filters)
    for result, filter_id in zip(results, filters):
        assert result["verified"] is True
        assert repr(filter_id) in result["message"]
    assert tracer.break_on_raised_exceptions is ("raised" in filters)
    assert tracer.break_on_uncaught_exceptions is ("uncaught" in filters)
    assert tracer.break_on_user_uncaught_exceptions is ("userUnhandled" in filters)
    assert tracer._exception_break_mode == (
        ExceptionBreakMode.ALWAYS if filters else ExceptionBreakMode.NEVER
    )


@pytest.mark.parametrize("break_mode", list(ExceptionBreakMode))
@pytest.mark.parametrize(
    "path",
    [
        None,
        [],
        [{"names": ["Python Exceptions"]}],
        [{"names": ["Python Exceptions"]}, {"names": ["ValueError", "RuntimeError"]}],
    ],
)
def test_exception_option_verification(exception_breakpoints, break_mode, path):
    tracer, configure = exception_breakpoints
    option = {"breakMode": break_mode.value}
    if path is not None:
        option["path"] = path
    (result,) = configure({"filters": [], "exceptionOptions": [option]})

    assert result["verified"] is True
    assert repr(break_mode.value) in result["message"]
    if path and len(path) > 1:
        assert "ValueError" in result["message"]
        assert "RuntimeError" in result["message"]
        assert tracer._exception_options == {
            "ValueError": break_mode,
            "RuntimeError": break_mode,
        }
        assert tracer._exception_break_mode == ExceptionBreakMode.NEVER
    else:
        assert "all exceptions" in result["message"]
        assert tracer._exception_options == {}
        assert tracer._exception_break_mode == break_mode
        assert tracer.break_on_raised_exceptions is (
            break_mode == ExceptionBreakMode.ALWAYS
        )
        assert tracer.break_on_uncaught_exceptions is (
            break_mode == ExceptionBreakMode.UNHANDLED
        )
        assert tracer.break_on_user_uncaught_exceptions is (
            break_mode == ExceptionBreakMode.USER_UNHANDLED
        )


def test_protocol_order_and_option_precedence(exception_breakpoints):
    tracer, configure = exception_breakpoints
    results = configure(
        {
            "filters": ["uncaught", "raised"],
            "filterOptions": [
                {"filterId": "raised", "condition": "x"},
                {"filterId": "uncaught"},
            ],
            "exceptionOptions": [
                {
                    "path": [
                        {"names": ["Python Exceptions"]},
                        {"names": ["ValueError"]},
                    ],
                    "breakMode": "never",
                },
                {
                    "path": [
                        {"names": ["Python Exceptions"]},
                        {"names": ["RuntimeError"]},
                    ],
                    "breakMode": "always",
                },
            ],
        }
    )
    assert [result["verified"] for result in results] == [
        False,
        False,
        False,
        False,
        True,
        True,
    ]
    for result, filter_id in zip(results[:2], ["uncaught", "raised"]):
        assert repr(filter_id) in result["message"]
        assert "precedence" in result["message"]
    assert "'raised'" in results[2]["message"]
    assert "precedence" in results[2]["message"]
    assert "'uncaught'" in results[3]["message"]
    assert "not supported" in results[3]["message"]
    assert "ValueError" in results[4]["message"]
    assert "RuntimeError" in results[5]["message"]
    assert tracer._exception_options == {
        "ValueError": ExceptionBreakMode.NEVER,
        "RuntimeError": ExceptionBreakMode.ALWAYS,
    }
    assert not tracer.break_on_raised_exceptions
    assert not tracer.break_on_uncaught_exceptions
    assert not tracer.break_on_user_uncaught_exceptions


@pytest.mark.parametrize("filters", [[], ["uncaught"]])
def test_configuration_replaces_previous_options(exception_breakpoints, filters):
    tracer, configure = exception_breakpoints
    configure(
        {
            "filters": ["raised"],
            "exceptionOptions": [
                {"breakMode": "always"},
                {
                    "path": [
                        {"names": ["Python Exceptions"]},
                        {"names": ["ValueError"]},
                    ],
                    "breakMode": "never",
                },
            ],
        }
    )
    results = configure({"filters": filters, "exceptionOptions": []})

    assert len(results) == len(filters)
    assert all(result["verified"] for result in results)
    assert tracer._exception_options == {}
    assert not tracer.break_on_raised_exceptions
    assert tracer.break_on_uncaught_exceptions is bool(filters)
    assert not tracer.break_on_user_uncaught_exceptions
    assert tracer._exception_break_mode == (
        ExceptionBreakMode.UNHANDLED if filters else ExceptionBreakMode.NEVER
    )


@pytest.mark.parametrize(
    "segments, expected_options, message",
    [
        ([{"names": ["ValueError"], "negate": True}], {}, "negat"),
        ([{"names": []}], {}, "No exception names"),
        ([{}], {}, "No exception names"),
        (
            [{"names": ["ValueError"]}, {"names": ["RuntimeError"]}],
            {
                "ValueError": ExceptionBreakMode.ALWAYS,
                "RuntimeError": ExceptionBreakMode.ALWAYS,
            },
            "Hierarchical",
        ),
        (
            [{"names": ["ValueError"], "negate": True}, {"names": ["RuntimeError"]}],
            {"RuntimeError": ExceptionBreakMode.ALWAYS},
            "negat",
        ),
    ],
)
def test_unsupported_paths_preserve_existing_name_matching(
    exception_breakpoints, segments, expected_options, message
):
    tracer, configure = exception_breakpoints
    (result,) = configure(
        {
            "filters": [],
            "exceptionOptions": [
                {
                    "path": [{"names": ["Python Exceptions"]}] + segments,
                    "breakMode": "always",
                }
            ],
        }
    )
    assert result["verified"] is False
    assert message in result["message"]
    assert tracer._exception_options == expected_options
    assert not tracer.break_on_raised_exceptions


@pytest.mark.parametrize("with_type_names", [False, True])
def test_negated_category_is_unverified(exception_breakpoints, with_type_names):
    tracer, configure = exception_breakpoints
    path = [{"names": ["Python Exceptions"], "negate": True}]
    if with_type_names:
        path.append({"names": ["RuntimeError"]})
    (result,) = configure(
        {"filters": [], "exceptionOptions": [{"path": path, "breakMode": "always"}]}
    )
    assert result["verified"] is False
    assert "category negation is not supported" in result["message"]
    assert tracer.break_on_raised_exceptions is (not with_type_names)
    assert tracer._exception_options == (
        {"RuntimeError": ExceptionBreakMode.ALWAYS} if with_type_names else {}
    )


@pytest.mark.parametrize("with_type_names", [False, True])
@pytest.mark.parametrize(
    "modes",
    [
        ("never", "always"),
        ("always", "never"),
        ("never", "never"),
        ("always", "always"),
    ],
)
def test_overridden_options_are_unverified(
    exception_breakpoints, with_type_names, modes
):
    tracer, configure = exception_breakpoints
    path = [{"names": ["Python Exceptions"]}]
    if with_type_names:
        path.append({"names": ["RuntimeError"]})
    results = configure(
        {
            "filters": [],
            "exceptionOptions": [{"path": path, "breakMode": mode} for mode in modes],
        }
    )
    for result, mode in zip(results, modes):
        expected = (
            mode == modes[-1]
            if with_type_names
            else mode == "always" or "always" not in modes
        )
        assert result["verified"] is expected
        if not expected:
            assert "overridden" in result["message"]
    if with_type_names:
        assert tracer._exception_options == {
            "RuntimeError": ExceptionBreakMode(modes[-1])
        }
    else:
        assert tracer.break_on_raised_exceptions is ("always" in modes)


@pytest.mark.parametrize("global_mode", list(ExceptionBreakMode))
@pytest.mark.parametrize("type_mode", list(ExceptionBreakMode))
@pytest.mark.parametrize("type_first", [False, True])
@pytest.mark.parametrize("category_only", [False, True])
def test_mixed_scope_option_verification_matches_runtime(
    exception_breakpoints, global_mode, type_mode, type_first, category_only
):
    tracer, configure = exception_breakpoints
    global_option = {"breakMode": global_mode.value}
    if category_only:
        global_option["path"] = [{"names": ["Python Exceptions"]}]
    type_option = {
        "path": [{"names": ["Python Exceptions"]}, {"names": ["RuntimeError"]}],
        "breakMode": type_mode.value,
    }
    options = [global_option, type_option]
    if type_first:
        options.reverse()
    results = configure({"filters": [], "exceptionOptions": options})
    global_result, type_result = results[::-1] if type_first else results

    assert global_result["verified"] is True
    assert tracer._exception_options == {"RuntimeError": type_mode}
    expected_verified = True
    for origin in ("raise", "reraise", "excepthook"):
        arguments = {
            "origin": origin,
            "exception_type_name": "RuntimeError",
            "is_same_raised": False,
            "is_same_uncaught": False,
            "exception_options": tracer._exception_options,
        }
        actual = resolve_exception_break_mode(
            **arguments,
            break_on_raised=tracer.break_on_raised_exceptions,
            break_on_uncaught=tracer.break_on_uncaught_exceptions,
            break_on_user_uncaught=tracer.break_on_user_uncaught_exceptions,
        )
        type_only = resolve_exception_break_mode(
            **arguments,
            break_on_raised=False,
            break_on_uncaught=False,
            break_on_user_uncaught=False,
        )
        expected_verified = expected_verified and actual == type_only

    assert type_result["verified"] is expected_verified
    if not expected_verified:
        assert "global" in type_result["message"].lower()


@pytest.mark.parametrize("condition", [{}, {"condition": ""}])
def test_raised_filter_option_without_condition_is_unconditional(
    exception_breakpoints, condition
):
    tracer, configure = exception_breakpoints
    enabled, unsupported = configure(
        {
            "filters": [],
            "filterOptions": [
                {"filterId": "raised", **condition},
                {"filterId": "uncaught", "condition": "True"},
            ],
        }
    )
    assert enabled["verified"] is True
    assert unsupported["verified"] is False
    assert "not supported" in unsupported["message"]
    assert tracer.break_on_raised_exceptions
    assert not tracer.break_on_uncaught_exceptions
    assert tracer._exception_options == {}


@pytest.mark.parametrize(
    "arguments",
    [
        {"filters": ["userUncaught"]},
        {"filters": [1]},
        {"filters": [], "filterOptions": [{}]},
        {"filters": [], "exceptionOptions": [{"breakMode": "invalid"}]},
        {"filters": [], "exceptionOptions": [{}]},
        {"filters": [], "exceptionOptions": [{"breakMode": "always", "path": 1}]},
        {
            "filters": [],
            "exceptionOptions": [
                {
                    "breakMode": "always",
                    "path": [{"names": ["Python Exceptions"]}, {"names": [1]}],
                }
            ],
        },
        {
            "filters": [],
            "exceptionOptions": [
                {
                    "breakMode": "always",
                    "path": [{"names": ["Python Exceptions"]}, {"negate": None}],
                }
            ],
        },
    ],
)
def test_invalid_entries_remain_request_errors(exception_breakpoints, arguments):
    _, configure = exception_breakpoints
    with pytest.raises(messaging.InvalidMessageError):
        configure(arguments)


def test_settrace_recursion_error_diagnostic(exception_breakpoints):
    from debugpy.server.tracing.settrace_engine import SettraceEngine

    tracer, configure = exception_breakpoints
    tracer._engine = SettraceEngine(tracer)

    (raised_result,) = configure({"filters": ["raised"]})
    assert raised_result["verified"] is True
    assert "sys.settrace" in raised_result["message"]
    assert "RecursionError" in raised_result["message"]

    (uncaught_result,) = configure({"filters": ["uncaught"]})
    assert uncaught_result["verified"] is True
    assert "sys.settrace" not in uncaught_result["message"]

    (filter_opt_result,) = configure(
        {"filters": [], "filterOptions": [{"filterId": "raised", "condition": "True"}]}
    )
    assert filter_opt_result["verified"] is True
    assert "sys.settrace" in filter_opt_result["message"]

    (rec_opt_result,) = configure(
        {
            "filters": [],
            "exceptionOptions": [
                {
                    "path": [
                        {"names": ["Python Exceptions"]},
                        {"names": ["RecursionError"]},
                    ],
                    "breakMode": "always",
                }
            ],
        }
    )
    assert rec_opt_result["verified"] is True
    assert "sys.settrace" in rec_opt_result["message"]

    (val_opt_result,) = configure(
        {
            "filters": [],
            "exceptionOptions": [
                {
                    "path": [
                        {"names": ["Python Exceptions"]},
                        {"names": ["ValueError"]},
                    ],
                    "breakMode": "always",
                }
            ],
        }
    )
    assert val_opt_result["verified"] is True
    assert "sys.settrace" not in val_opt_result["message"]

