# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for debugpy.common.json numeric conversion."""

from decimal import Decimal
from fractions import Fraction

import pytest

from debugpy.common import json


class TestConverter:
    """Pins the numeric types that json._converter accepts.

    _converter deliberately narrows from numbers.Number to int and float, because
    DAP number payloads are only ever int or float. These tests guard that contract
    against accidental future widening (e.g. re-adding Decimal/complex/Fraction) or
    narrowing (e.g. dropping float).
    """

    def test_converts_int(self):
        assert json._converter("42", (int,)) == 42

    def test_converts_float(self):
        assert json._converter("3.5", (float,)) == 3.5

    def test_first_matching_type_wins(self):
        # int is listed first, so "10" is converted with int, not float.
        result = json._converter("10", (int, float))
        assert result == 10
        assert type(result) is int

    def test_returns_none_for_invalid_value(self):
        assert json._converter("not-a-number", (int,)) is None

    @pytest.mark.parametrize("classinfo_type", [Decimal, complex, Fraction])
    def test_unsupported_numeric_types_not_converted(self, classinfo_type):
        # Decimal, complex, and Fraction are numbers.Number subclasses that are
        # intentionally NOT accepted; _converter returns None instead of converting.
        assert json._converter("1", (classinfo_type,)) is None

    def test_unsupported_type_ignored_when_mixed_with_supported(self):
        # Only the supported int entry drives conversion; the Decimal entry is skipped.
        assert json._converter("7", (Decimal, int)) == 7

    @pytest.mark.parametrize("value", ["false", "true", "0", "1"])
    def test_bool_not_converted(self, value):
        # bool("false") is True, so strings must not be converted to bool.
        assert json._converter(value, (bool,)) is None

    @pytest.mark.parametrize("value", [(), None, 1.5, [1]])
    def test_non_str_not_converted(self, value):
        assert json._converter(value, (int,)) is None


class TestOfType:
    def test_converts_zero(self):
        assert json.of_type(int)("0") == 0
        assert json.of_type(float)("0.0") == 0.0

    @pytest.mark.parametrize("value", ["false", "true"])
    def test_rejects_str_for_bool(self, value):
        with pytest.raises(TypeError, match="must be bool"):
            json.of_type(bool)(value)

    def test_missing_value(self):
        assert json.of_type(int, optional=True)(()) == ()
        with pytest.raises(ValueError, match="must be specified"):
            json.of_type(int)(())

    @pytest.mark.parametrize("value", [None, 1.5, [1]])
    def test_rejects_non_str_of_wrong_type(self, value):
        with pytest.raises(TypeError, match="must be int"):
            json.of_type(int)(value)
