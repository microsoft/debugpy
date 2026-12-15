# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest

from debugpy.common import messaging
from tests import debug


expected_at_line = {
    "in_do_something": [
        {
            "label": "SomeClass",
            "sortText": "0_SomeClass",
            "type": "class",
            "start": 0,
            "length": 4,
        },
        {
            "label": "someFunction",
            "sortText": "0_someFunction",
            "type": "function",
            "start": 0,
            "length": 4,
        },
        {
            "label": "someVariable",
            "sortText": "0_someVariable",
            "type": "field",
            "start": 0,
            "length": 4,
        },
    ],
    "in_some_function": [
        {
            "label": "SomeClass",
            "sortText": "0_SomeClass",
            "type": "class",
            "start": 0,
            "length": 4,
        },
        {
            "label": "someFunction",
            "sortText": "0_someFunction",
            "type": "function",
            "start": 0,
            "length": 4,
        },
        {
            "label": "someVar",
            "sortText": "0_someVar",
            "type": "field",
            "start": 0,
            "length": 4,
        },
        {
            "label": "someVariable",
            "sortText": "0_someVariable",
            "type": "field",
            "start": 0,
            "length": 4,
        },
    ],
    "done": [
        {
            "label": "SomeClass",
            "sortText": "0_SomeClass",
            "type": "class",
            "start": 0,
            "length": 4,
        },
        {
            "label": "someFunction",
            "sortText": "0_someFunction",
            "type": "function",
            "start": 0,
            "length": 4,
        },
    ],
}


@pytest.mark.parametrize("line", sorted(expected_at_line.keys()))
def test_completions_scope(pyfile, line, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()

        class SomeClass:
            def __init__(self, someVar):
                self.some_var = someVar

            def do_someting(self):
                someVariable = self.some_var
                return someVariable  # @in_do_something

        def someFunction(someVar):
            someVariable = someVar
            return SomeClass(someVariable).do_someting()  # @in_some_function

        someFunction("value")
        print("done")  # @done

    expected = sorted(expected_at_line[line], key=lambda t: t["label"])

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, [code_to_debug.lines[line]])

        stop = session.wait_for_stop("breakpoint")
        completions = session.request(
            "completions", {"text": "some", "frameId": stop.frame_id, "column": 5}
        )
        targets = sorted(completions["targets"], key=lambda t: t["label"])
        assert targets == expected

        session.request_continue()


def test_completions_cases(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import debuggee

        debuggee.setup()
        a = 1
        b = {"one": 1, "two": 2}
        c = 3
        print([a, b, c])  # @break

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, [code_to_debug.lines["break"]])

        stop = session.wait_for_stop()

        completions = session.request(
            "completions", {"frameId": stop.frame_id, "text": "b.", "column": 3}
        )
        labels = set(target["label"] for target in completions["targets"])
        assert labels >= {"get", "items", "keys", "setdefault", "update", "values"}

        completions = session.request(
            "completions",
            {"frameId": stop.frame_id, "text": "x = b.setdefault", "column": 13},
        )
        assert completions["targets"] == [
            {
                "label": "setdefault",
                "sortText": "0_setdefault",
                "length": 6,
                "start": 6,
                "type": "function",
            }
        ]

        completions = session.request(
            "completions", {"frameId": stop.frame_id, "text": "not_there", "column": 10}
        )
        assert not completions["targets"]

        with pytest.raises(messaging.MessageHandlingError):
            completions = session.request(
                "completions",
                {
                    "frameId": 9999999,  # nonexistent frameId
                    "text": "not_there",
                    "column": 10,
                },
            )

        session.request_continue()


def test_completions_rank_public_before_private(pyfile, target, run):
    @pyfile
    def code_to_debug():
        import functools

        import debuggee

        debuggee.setup()

        class Example:
            def __init__(self):
                self._private = 1
                self.public_attr = 2
                self.bar_calls = 0
                self.cached_calls = 0

            @property
            def bar(self):
                self.bar_calls += 1
                return "bar_value"

            @property
            def _private_prop(self):
                self.bar_calls += 1
                return "private_value"

            @functools.cached_property
            def cached_prop(self):
                self.cached_calls += 1
                return "cached_value"

            def method(self):
                return 3

        example = Example()
        _local_private = 10
        local_public = 20
        print(example, _local_private, local_public)  # @break

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(code_to_debug, [code_to_debug.lines["break"]])

        stop = session.wait_for_stop("breakpoint")

        # Attribute completion: public properties/members before _private before __dunder__
        completions = session.request(
            "completions", {"frameId": stop.frame_id, "text": "example.", "column": 9}
        )
        targets = completions["targets"]
        labels = [t["label"] for t in targets]
        by_label = {t["label"]: t for t in targets}

        for expected_name in (
            "bar",
            "cached_prop",
            "method",
            "public_attr",
            "_private",
            "_private_prop",
            "__class__",
        ):
            assert expected_name in by_label

        assert by_label["bar"]["type"] == "property"
        assert by_label["_private_prop"]["type"] == "property"
        assert by_label["cached_prop"]["type"] == "property"

        # Wire order ranks public ahead of single-underscore private ahead of dunder
        assert labels.index("bar") < labels.index("_private")
        assert labels.index("bar") < labels.index("_private_prop")
        assert labels.index("public_attr") < labels.index("_private")
        assert labels.index("_private") < labels.index("__class__")

        # Client sorting by sortText preserves the same ranking
        assert [t["sortText"] for t in targets] == sorted(
            t["sortText"] for t in targets
        )
        assert by_label["bar"]["sortText"] < by_label["_private"]["sortText"]
        assert by_label["_private"]["sortText"] < by_label["__class__"]["sortText"]

        # Property getters must not be invoked during completion
        bar_calls = session.request(
            "evaluate",
            {
                "frameId": stop.frame_id,
                "expression": "(example.bar_calls, example.cached_calls)",
            },
        )
        assert bar_calls["result"] == "(0, 0)"

        # Private prefix still returns both _private and __dunder__, ranking _private first
        priv_completions = session.request(
            "completions", {"frameId": stop.frame_id, "text": "example._", "column": 10}
        )
        priv_labels = [t["label"] for t in priv_completions["targets"]]
        assert priv_labels.index("_private") < priv_labels.index("__class__")

        # Local/global completions also rank public ahead of _private ahead of __dunder__
        local_completions = session.request(
            "completions", {"frameId": stop.frame_id, "text": "", "column": 1}
        )
        local_labels = [t["label"] for t in local_completions["targets"]]
        assert local_labels.index("local_public") < local_labels.index("_local_private")
        assert local_labels.index("_local_private") < local_labels.index("__name__")

        session.request_continue()
