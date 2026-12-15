# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import pytest

from tests import debug
from tests.patterns import some
from tests.timeline import Event


@pytest.mark.parametrize("module", ["module", ""])
@pytest.mark.parametrize("line", ["line", ""])
def test_stack_format(pyfile, target, run, module, line):
    @pyfile
    def code_to_debug():
        import debuggee
        from test_module import do_something

        debuggee.setup()
        do_something()

    @pyfile
    def test_module():
        def do_something():
            print("break here")  # @bp

    with debug.Session() as session:
        with run(session, target(code_to_debug)):
            session.set_breakpoints(test_module, all)

        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(test_module, line="bp")]
        )
        stack_trace = session.request(
            "stackTrace",
            {
                "threadId": stop.thread_id,
                "format": {"module": bool(module), "line": bool(line)},
            },
        )
        assert stack_trace["totalFrames"] > 0
        name = stack_trace["stackFrames"][0]["name"]
        if line:
            assert (": " + str(test_module.lines["bp"])) in name
        if module:
            assert "test_module" in name
        session.request_continue()


def test_module_events(pyfile, target, run):
    @pyfile
    def module2():
        def do_more_things():
            print("done")  # @bp

    @pyfile
    def module1():
        import module2

        def do_something():
            module2.do_more_things()

    @pyfile
    def test_code():
        import debuggee

        debuggee.setup()

        from module1 import do_something

        do_something()

    with debug.Session() as session:
        with run(session, target(test_code)):
            session.set_breakpoints(module2, all)

        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(module2, line="bp")]
        )

        expected_modules = {
            "__main__": some.path(test_code),
            "module1": some.path(module1),
            "module2": some.path(module2),
        }

        def module_event(name):
            return Event(
                "module",
                some.dict.containing(
                    {"module": some.dict.containing({"name": name})}
                ),
            )

        # Module events are asynchronous, so wait for the specific modules that
        # this test requires rather than relying on their count or order.
        session.timeline.wait_until_realized(
            module_event("__main__")
            & module_event("module1")
            & module_event("module2")
        )
        modules = {
            event.body["module"]["name"]: event.body["module"]["path"]
            for event in session.all_occurrences_of(Event("module"))
        }
        assert "__mp_main__" not in modules
        assert modules == some.dict.containing(expected_modules)

        events_before = session.all_occurrences_of(Event("module"))
        event_ids = [event.body["module"]["id"] for event in events_before]
        ids_by_name = {
            event.body["module"]["name"]: event.body["module"]["id"]
            for event in events_before
        }
        names = ("module2", "module1", "__main__")
        expected_ids = [ids_by_name[name] for name in names]
        response = session.request("modules", {})
        modules_by_name = {module["name"]: module for module in response["modules"]}
        repeated_stack = session.request("stackTrace", {"threadId": stop.thread_id})
        stack_page = session.request(
            "stackTrace", {"threadId": stop.thread_id, "startFrame": 1, "levels": 1}
        )
        assert len(event_ids) == len(set(event_ids))
        assert {event.body["reason"] for event in events_before} == {"new"}
        assert [frame["moduleId"] for frame in stop.frames[:3]] == expected_ids
        assert [modules_by_name[name]["id"] for name in names] == expected_ids
        assert [
            frame["moduleId"] for frame in repeated_stack["stackFrames"][:3]
        ] == expected_ids
        assert [
            frame["moduleId"] for frame in stack_page["stackFrames"]
        ] == expected_ids[1:2]
        # The responses are a protocol barrier for their preceding module events.
        assert session.all_occurrences_of(Event("module")) == events_before

        session.request_continue()


def test_modules_request(pyfile, target, run):
    """Test the DAP 'modules' request returns loaded modules."""
    @pyfile
    def test_module():
        def do_something():
            print("done")  # @bp

    @pyfile
    def test_code():
        import debuggee

        debuggee.setup()

        from test_module import do_something

        do_something()

    with debug.Session() as session:
        with run(session, target(test_code)):
            session.set_breakpoints(test_module, all)

        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(test_module, line="bp")]
        )

        # Request modules
        modules_response = session.request("modules", {})
        
        # Verify response structure
        assert "modules" in modules_response
        assert "totalModules" in modules_response
        assert isinstance(modules_response["modules"], list)
        assert isinstance(modules_response["totalModules"], int)
        assert modules_response["totalModules"] > 0
        
        # Build a dict of module names to check for expected modules
        module_names = {m["name"] for m in modules_response["modules"]}
        
        # We should at least have these core modules loaded
        assert "sys" in module_names
        assert "os" in module_names
        assert "__mp_main__" not in module_names
        
        # Check module structure - each module must have id and name
        for module in modules_response["modules"]:
            assert "id" in module
            assert "name" in module
            assert isinstance(module["id"], int)
            assert isinstance(module["name"], str)
            # path is optional but should be a string if present
            if "path" in module:
                assert isinstance(module["path"], str)
            # version is optional but should be a string if present
            if "version" in module:
                assert isinstance(module["version"], str)

        ids_by_name = {
            module["name"]: module["id"] for module in modules_response["modules"]
        }
        assert len(set(ids_by_name.values())) == len(ids_by_name)
        assert stop.frames[0]["moduleId"] == ids_by_name["test_module"]
        assert stop.frames[1]["moduleId"] == ids_by_name["__main__"]
        repeated = session.request("modules", {})
        assert {
            module["name"]: module["id"] for module in repeated["modules"]
        } == ids_by_name

        session.request_continue()


def test_modules_request_paging(pyfile, target, run):
    """Test the DAP 'modules' request with paging (startModule/moduleCount)."""
    @pyfile
    def test_code():
        import debuggee

        debuggee.setup()
        print("break here")  # @bp

    with debug.Session() as session:
        with run(session, target(test_code)):
            session.set_breakpoints(test_code, all)

        stop = session.wait_for_stop(
            "breakpoint", expected_frames=[some.dap.frame(test_code, line="bp")]
        )

        # First, get all modules
        all_modules = session.request("modules", {})
        total = all_modules["totalModules"]
        assert total > 5, "Need enough modules to test paging"
        
        # Request first 3 modules
        first_page = session.request("modules", {"startModule": 0, "moduleCount": 3})
        assert len(first_page["modules"]) == 3
        assert first_page["totalModules"] == total
        
        # Request next 3 modules
        second_page = session.request("modules", {"startModule": 3, "moduleCount": 3})
        assert len(second_page["modules"]) == 3
        assert second_page["totalModules"] == total
        
        # Verify pages don't overlap
        first_ids = {m["id"] for m in first_page["modules"]}
        second_ids = {m["id"] for m in second_page["modules"]}
        assert first_ids.isdisjoint(second_ids), "Pages should not overlap"

        assert first_page["modules"] == all_modules["modules"][:3]
        assert second_page["modules"] == all_modules["modules"][3:6]
        main_index = next(
            index
            for index, module in enumerate(all_modules["modules"])
            if module["name"] == "__main__"
        )
        arguments = {"startModule": main_index, "moduleCount": 1}
        main_page = session.request("modules", arguments)
        assert main_page["modules"] == all_modules["modules"][main_index : main_index + 1]
        assert main_page["modules"][0]["id"] == stop.frames[0]["moduleId"]
        assert session.request("modules", arguments) == main_page
        for arguments in ({"startModule": 3}, {"startModule": 3, "moduleCount": 0}):
            remainder = session.request("modules", arguments)
            assert remainder == {
                "modules": all_modules["modules"][3:],
                "totalModules": total,
            }
        past_end = session.request("modules", {"startModule": total, "moduleCount": 1})
        assert past_end == {"modules": [], "totalModules": total}

        session.request_continue()
