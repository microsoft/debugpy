# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for the security-hardening helpers added under the mf3 epic.

These cover the pure, platform-independent helpers:
- constant-time token comparison (debugpy.common.util.tokens_equal)
- command-line token redaction (debugpy.common.util.redact_argv_tokens)
- the safe JSON format-spec parser (debugpy.common.json)
- the listener bind policy (debugpy.common.sockets)
"""

import pytest

from debugpy.common import json, sockets, util


class TestTokensEqual:
    def test_equal_strings(self):
        assert util.tokens_equal("abc123", "abc123") is True

    def test_mismatched_strings(self):
        assert util.tokens_equal("abc123", "abc124") is False

    def test_both_none(self):
        assert util.tokens_equal(None, None) is True

    def test_one_none(self):
        assert util.tokens_equal("abc", None) is False
        assert util.tokens_equal(None, "abc") is False

    def test_non_string_actual(self):
        # A missing optional DAP property can arrive as () rather than a str.
        assert util.tokens_equal("abc", ()) is False

    def test_length_mismatch(self):
        assert util.tokens_equal("abc", "abcdef") is False


class TestRedactArgvTokens:
    def test_redacts_value_after_token_flag(self):
        argv = ["python", "--server-access-token", "s3cr3t", "--port", "5678"]
        assert util.redact_argv_tokens(argv) == [
            "python",
            "--server-access-token",
            "<redacted>",
            "--port",
            "5678",
        ]

    def test_redacts_multiple_token_flags(self):
        argv = ["--access-token", "a", "--adapter-access-token", "b"]
        assert util.redact_argv_tokens(argv) == [
            "--access-token",
            "<redacted>",
            "--adapter-access-token",
            "<redacted>",
        ]

    def test_no_token_flag_is_unchanged(self):
        argv = ["python", "--port", "5678"]
        assert util.redact_argv_tokens(argv) == argv

    def test_does_not_mutate_input(self):
        argv = ["--access-token", "secret"]
        util.redact_argv_tokens(argv)
        assert argv == ["--access-token", "secret"]


class TestJsonFormatSpec:
    def test_empty_spec_uses_default_encoder(self):
        assert format(json.repr({"a": 1})) == json.JsonObject.json_encoder.encode(
            {"a": 1}
        )

    def test_indent_and_sort_keys(self):
        result = format(json.repr({"b": 1, "a": 2}), "indent=2,sort_keys=True")
        assert result == '{\n  "a": 2,\n  "b": 1\n}'

    def test_separators_tuple_is_kept_intact(self):
        result = format(json.repr({"a": 1, "b": 2}), "separators=(',', ':')")
        assert result == '{"a":1,"b":2}'

    def test_rejects_non_literal_spec(self):
        with pytest.raises(ValueError):
            format(json.repr({"a": 1}), "indent=__import__('os')")

    def test_rejects_arbitrary_call(self):
        with pytest.raises(ValueError):
            format(json.repr({"a": 1}), "indent=open('x')")


class TestListenPolicy:
    @pytest.mark.parametrize(
        "host",
        [None, "", "localhost", "127.0.0.1", "127.0.0.5", "::1"],
    )
    def test_loopback_hosts(self, host):
        assert sockets.is_loopback_host(host) is True

    @pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "example.com", "::"])
    def test_non_loopback_hosts(self, host):
        assert sockets.is_loopback_host(host) is False

    def test_loopback_bind_always_allowed(self, monkeypatch):
        monkeypatch.delenv(sockets.ALLOW_REMOTE_ENV, raising=False)
        # Must not raise.
        sockets.enforce_listen_policy("test", "127.0.0.1", has_access_token=False)

    def test_non_loopback_refused_without_opt_in(self, monkeypatch):
        monkeypatch.delenv(sockets.ALLOW_REMOTE_ENV, raising=False)
        with pytest.raises(RuntimeError, match="non-loopback"):
            sockets.enforce_listen_policy("test", "0.0.0.0", has_access_token=False)

    def test_non_loopback_allowed_with_opt_in(self, monkeypatch):
        monkeypatch.setenv(sockets.ALLOW_REMOTE_ENV, "1")
        # Opted in: must not raise even without a token (a warning is logged).
        sockets.enforce_listen_policy("test", "0.0.0.0", has_access_token=False)

    @pytest.mark.parametrize("value", ["", "0", "false", "no", "off"])
    def test_falsey_opt_in_values_refuse(self, monkeypatch, value):
        monkeypatch.setenv(sockets.ALLOW_REMOTE_ENV, value)
        with pytest.raises(RuntimeError):
            sockets.enforce_listen_policy("test", "0.0.0.0", has_access_token=False)
