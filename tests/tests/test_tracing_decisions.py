# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for the stateless tracing decision helpers.

These exercise the pure core of the step-completion and exception-break-mode
decisions directly, without spawning a debuggee or starting a tracing engine.
The decision module imports `sys.monitoring`-era types, so the suite is skipped
on Python < 3.12 like the other tracing unit tests.
"""

import sys

import pytest

if sys.version_info < (3, 12):
    pytest.skip("tracing engine requires Python 3.12+", allow_module_level=True)

from debugpy.server.tracing.decisions import (  # noqa: E402
    is_frame_filtered_out,
    is_step_landing_excluded,
    resolve_exception_break_mode,
)
from debugpy.server.tracing.frames import ExceptionBreakMode  # noqa: E402

ALWAYS = ExceptionBreakMode.ALWAYS
UNHANDLED = ExceptionBreakMode.UNHANDLED
USER_UNHANDLED = ExceptionBreakMode.USER_UNHANDLED


@pytest.mark.parametrize(
    "is_internal_frame, is_library_frame, just_my_code, rule_excluded, expected",
    [
        pytest.param(True, False, False, None, True, id="internal-always-excluded"),
        pytest.param(
            True, True, True, False, True, id="internal-wins-over-include-rule"
        ),
        pytest.param(False, True, True, None, True, id="library-excluded-under-jmc"),
        pytest.param(
            False, True, True, False, False, id="library-included-by-rule-under-jmc"
        ),
        pytest.param(False, True, False, None, False, id="library-allowed-without-jmc"),
        pytest.param(
            False, True, False, True, True, id="library-excluded-by-rule-without-jmc"
        ),
        pytest.param(False, False, True, None, False, id="user-frame-jmc-on"),
        pytest.param(False, False, False, None, False, id="user-frame-jmc-off"),
        pytest.param(
            False, False, True, True, True, id="user-frame-excluded-by-rule-jmc-on"
        ),
        pytest.param(
            False, False, False, True, True, id="user-frame-excluded-by-rule-jmc-off"
        ),
        pytest.param(
            False, False, True, False, False, id="user-frame-included-by-rule"
        ),
    ],
)
def test_is_step_landing_excluded(
    is_internal_frame, is_library_frame, just_my_code, rule_excluded, expected
):
    assert (
        is_step_landing_excluded(
            is_internal_frame=is_internal_frame,
            is_library_frame=is_library_frame,
            just_my_code=just_my_code,
            rule_excluded=rule_excluded,
        )
        is expected
    )
    assert (
        is_frame_filtered_out(
            is_internal_frame=is_internal_frame,
            is_library_frame=is_library_frame,
            just_my_code=just_my_code,
            rule_excluded=rule_excluded,
        )
        is expected
    )


def _resolve(**overrides):
    kwargs = dict(
        origin="raise",
        exception_type_name="ValueError",
        is_same_raised=False,
        is_same_uncaught=False,
        break_on_raised=False,
        break_on_uncaught=False,
        break_on_user_uncaught=False,
        exception_options={},
    )
    kwargs.update(overrides)
    return resolve_exception_break_mode(**kwargs)


class TestGlobalFilters:
    def test_no_filters_no_stop(self):
        assert _resolve() == (False, None)

    @pytest.mark.parametrize("origin", ["raise", "reraise"])
    def test_break_on_raised_stops_always(self, origin):
        assert _resolve(origin=origin, break_on_raised=True) == (True, ALWAYS)

    def test_break_on_raised_ignores_excepthook(self):
        assert _resolve(origin="excepthook", break_on_raised=True) == (False, None)

    def test_break_on_raised_dedup(self):
        assert _resolve(break_on_raised=True, is_same_raised=True) == (False, None)

    def test_break_on_uncaught_stops_at_excepthook(self):
        assert _resolve(origin="excepthook", break_on_uncaught=True) == (
            True,
            UNHANDLED,
        )

    def test_break_on_user_uncaught_stops_at_excepthook(self):
        assert _resolve(origin="excepthook", break_on_user_uncaught=True) == (
            True,
            USER_UNHANDLED,
        )

    def test_uncaught_takes_precedence_over_user_uncaught(self):
        assert _resolve(
            origin="excepthook",
            break_on_uncaught=True,
            break_on_user_uncaught=True,
        ) == (True, UNHANDLED)

    def test_uncaught_dedup(self):
        assert _resolve(
            origin="excepthook", break_on_uncaught=True, is_same_uncaught=True
        ) == (False, None)

    def test_uncaught_ignores_raise_origin(self):
        assert _resolve(origin="raise", break_on_uncaught=True) == (False, None)


class TestExceptionOptions:
    def test_always_option_stops_on_raise(self):
        assert _resolve(
            origin="raise", exception_options={"ValueError": ALWAYS}
        ) == (True, ALWAYS)

    def test_always_option_ignores_excepthook(self):
        assert _resolve(
            origin="excepthook", exception_options={"ValueError": ALWAYS}
        ) == (False, None)

    def test_always_option_dedup(self):
        assert _resolve(
            origin="raise",
            is_same_raised=True,
            exception_options={"ValueError": ALWAYS},
        ) == (False, None)

    def test_unhandled_option_stops_at_excepthook(self):
        assert _resolve(
            origin="excepthook", exception_options={"ValueError": UNHANDLED}
        ) == (True, UNHANDLED)

    def test_user_unhandled_option_stops_at_excepthook(self):
        assert _resolve(
            origin="excepthook",
            exception_options={"ValueError": USER_UNHANDLED},
        ) == (True, USER_UNHANDLED)

    def test_option_only_for_matching_type(self):
        assert _resolve(
            origin="raise", exception_options={"KeyError": ALWAYS}
        ) == (False, None)

    def test_global_filter_takes_precedence_over_option(self):
        # break_on_raised already stops with ALWAYS; the option is not consulted.
        assert _resolve(
            origin="raise",
            break_on_raised=True,
            exception_options={"ValueError": UNHANDLED},
        ) == (True, ALWAYS)
