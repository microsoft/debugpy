# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Unit tests for debugpy.server.path_mapping.PathMapper.

``PathMapper`` is pure path-translation logic, so it is exercised directly here
rather than through a live remote-debug session (see
tests/debugpy/test_path_mapping.py for the end-to-end wiring smoke).

Client roots are lexical and need not exist on the server. Server roots use
native filesystem normalization; pure translation is also tested with both
path flavors independently of the test host.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from threading import Event
from types import SimpleNamespace

import pytest

from debugpy.common import messaging
from debugpy.server import path_mapping
from debugpy.server.path_mapping import PathMapper, _translate_path

REMOTE_ROOT = os.path.abspath(os.path.join(os.sep, "remote", "app"))


def test_local_to_remote_round_trip(tmp_path):
    local_root = tmp_path / "proj"
    local_root.mkdir()
    mapper = PathMapper([{"localRoot": str(local_root), "remoteRoot": REMOTE_ROOT}])

    local_file = local_root / "pkg" / "mod.py"
    expected = os.path.join(REMOTE_ROOT, "pkg", "mod.py")
    assert mapper.local_to_remote(str(local_file)) == expected


def test_remote_to_local_round_trip(tmp_path):
    local_root = tmp_path / "proj"
    local_root.mkdir()
    mapper = PathMapper([{"localRoot": str(local_root), "remoteRoot": REMOTE_ROOT}])

    remote_file = os.path.join(REMOTE_ROOT, "pkg", "mod.py")
    expected = str(local_root / "pkg" / "mod.py")
    assert mapper.remote_to_local(remote_file) == expected


def test_round_trip_is_symmetric(tmp_path):
    local_root = tmp_path / "proj"
    local_root.mkdir()
    mapper = PathMapper([{"localRoot": str(local_root), "remoteRoot": REMOTE_ROOT}])

    local_file = str(local_root / "a" / "b.py")
    remote = mapper.local_to_remote(local_file)
    assert mapper.remote_to_local(remote) == str(local_root / "a" / "b.py")


def test_unmapped_paths_return_none(tmp_path):
    local_root = tmp_path / "proj"
    local_root.mkdir()
    mapper = PathMapper([{"localRoot": str(local_root), "remoteRoot": REMOTE_ROOT}])

    assert mapper.local_to_remote(str(tmp_path / "other" / "x.py")) is None
    assert mapper.remote_to_local(os.sep + os.path.join("elsewhere", "x.py")) is None


def test_root_path_maps_without_trailing_separator(tmp_path):
    local_root = tmp_path / "proj"
    local_root.mkdir()
    mapper = PathMapper([{"localRoot": str(local_root), "remoteRoot": REMOTE_ROOT}])

    # Translating the root itself yields the opposite root, with no trailing sep.
    assert mapper.local_to_remote(str(local_root)) == REMOTE_ROOT
    assert mapper.remote_to_local(REMOTE_ROOT) == str(local_root)


def test_multiple_mappings_select_correct_root(tmp_path):
    proj_a = tmp_path / "a"
    proj_b = tmp_path / "b"
    proj_a.mkdir()
    proj_b.mkdir()
    remote_base = os.path.abspath(os.path.join(os.sep, "remote"))
    remote_a = os.path.join(remote_base, "a")
    remote_b = os.path.join(remote_base, "b")
    mapper = PathMapper(
        [
            {"localRoot": str(proj_a), "remoteRoot": remote_a},
            {"localRoot": str(proj_b), "remoteRoot": remote_b},
        ]
    )

    assert mapper.local_to_remote(str(proj_a / "x.py")) == os.path.join(remote_a, "x.py")
    assert mapper.local_to_remote(str(proj_b / "y.py")) == os.path.join(remote_b, "y.py")


def test_remote_root_dot_resolves_to_cwd(tmp_path):
    local_root = tmp_path / "proj"
    local_root.mkdir()
    mapper = PathMapper([{"localRoot": str(local_root), "remoteRoot": "."}])

    remote_file = os.path.join(os.getcwd(), "mod.py")
    assert mapper.remote_to_local(remote_file) == str(local_root / "mod.py")


def test_server_remote_root_replaces_only_dot_and_preserves_mapping_order(tmp_path):
    local_root = str(tmp_path / "project")
    sandbox = tmp_path / "sandbox"
    explicit = tmp_path / "explicit"
    mapper = PathMapper(
        [
            {"localRoot": local_root, "remoteRoot": "."},
            {"localRoot": str(tmp_path / "other"), "remoteRoot": str(explicit)},
        ],
        remote_root=str(sandbox),
    )

    assert mapper.local_to_remote(os.path.join(local_root, "app.py")) == str(
        sandbox / "app.py"
    )
    assert mapper.remote_to_local(str(sandbox / "app.py")) == os.path.join(
        local_root, "app.py"
    )
    assert mapper.local_to_remote(str(tmp_path / "other" / "app.py")) == str(
        explicit / "app.py"
    )
    assert mapper.remote_to_local(str(explicit / "app.py")) == str(
        tmp_path / "other" / "app.py"
    )
    assert mapper.local_to_remote(os.path.join(local_root, "app.py")) != str(
        Path.cwd() / "app.py"
    )


def test_remote_root_relative_subdir_resolves_to_cwd(tmp_path):
    # Regression coverage for https://github.com/microsoft/debugpy/pull/1803:
    # a relative remoteRoot (not just the literal ".") must be resolved to an
    # absolute path relative to the debuggee's working directory.
    local_root = tmp_path / "proj"
    local_root.mkdir()
    mapper = PathMapper(
        [{"localRoot": str(local_root), "remoteRoot": os.path.join(".", "remote")}]
    )

    remote_file = os.path.join(os.getcwd(), "remote", "pkg", "mod.py")
    assert mapper.remote_to_local(remote_file) == str(local_root / "pkg" / "mod.py")

    # And the reverse mapping resolves the relative root the same way.
    local_file = str(local_root / "pkg" / "mod.py")
    assert mapper.local_to_remote(local_file) == remote_file


def test_is_mapped_reflects_remote_coverage(tmp_path):
    local_root = tmp_path / "proj"
    local_root.mkdir()
    mapper = PathMapper([{"localRoot": str(local_root), "remoteRoot": REMOTE_ROOT}])

    assert mapper.is_mapped(os.path.join(REMOTE_ROOT, "mod.py")) is True
    assert mapper.is_mapped(os.sep + os.path.join("nope", "mod.py")) is False


def test_incomplete_mappings_are_ignored(tmp_path):
    local_root = tmp_path / "proj"
    local_root.mkdir()
    mapper = PathMapper(
        [
            {"localRoot": str(local_root)},  # missing remoteRoot
            {"remoteRoot": REMOTE_ROOT},  # missing localRoot
        ]
    )

    assert mapper.local_to_remote(str(local_root / "x.py")) is None
    assert mapper.remote_to_local(os.path.join(REMOTE_ROOT, "x.py")) is None


@pytest.mark.parametrize(
    "local_root,local_file",
    [
        ("/home/client/project", "/home/client/project/pkg/file with spaces.py"),
        ("/home/client/project/", "/home/client/project/pkg/file with spaces.py"),
        (r"C:\Editor\Project", r"c:\editor\project\pkg\file with spaces.py"),
        ("C:/Editor/Project/", "c:/editor/project/pkg/file with spaces.py"),
        (r"\\Editor\Share\Project", r"\\editor\share\project\pkg\file with spaces.py"),
    ],
)
def test_client_conventions_are_independent_of_host(tmp_path, local_root, local_file):
    remote_root = str(tmp_path.resolve() / "server project")
    mapper = PathMapper([{"localRoot": local_root, "remoteRoot": remote_root}])
    suffix = ("pkg", "file with spaces.py")
    expected_remote = str(Path(remote_root).joinpath(*suffix))
    local_type = PurePosixPath if local_root.startswith("/") else PureWindowsPath
    expected_local = str(local_type(local_root).joinpath(*suffix))

    assert mapper.local_to_remote(local_file) == expected_remote
    assert mapper.remote_to_local(expected_remote) == expected_local
    assert mapper.local_to_remote(local_root) == remote_root
    assert mapper.remote_to_local(remote_root) == str(local_type(local_root))
    assert mapper.local_to_remote(local_root.rstrip("/\\") + "-other/app.py") is None
    assert mapper.remote_to_local(remote_root + "-other" + os.sep + "app.py") is None


@pytest.mark.parametrize(
    "client_root,server_root,relative",
    [
        (
            PurePosixPath("/home/editor/project"),
            PureWindowsPath(r"C:\server"),
            ("pkg", "app.py"),
        ),
        (
            PureWindowsPath(r"C:\Editor"),
            PurePosixPath("/srv/project"),
            ("pkg", "app.py"),
        ),
        (PurePosixPath("/"), PureWindowsPath("C:\\"), ()),
        (PureWindowsPath("\\\\host\\share\\"), PurePosixPath("/"), ()),
        (
            PurePosixPath("/"),
            PureWindowsPath("\\\\host\\share\\"),
            ("pkg with spaces", "app.py"),
        ),
    ],
)
def test_pure_translation_in_both_os_directions(client_root, server_root, relative):
    client_path = client_root.joinpath(*relative)
    server_path = server_root.joinpath(*relative)
    assert _translate_path(client_path, client_root, server_root) == str(server_path)
    assert _translate_path(server_path, server_root, client_root) == str(client_path)


@pytest.mark.parametrize(
    "root,path,expected",
    [
        (
            PureWindowsPath(r"C:\Project"),
            PureWindowsPath(r"c:\project\App.py"),
            "/srv/App.py",
        ),
        (PureWindowsPath(r"C:\Project"), PureWindowsPath(r"C:\Project2\App.py"), None),
        (PureWindowsPath(r"C:\Project"), PureWindowsPath(r"D:\Project\App.py"), None),
        (
            PureWindowsPath(r"\\host\share"),
            PureWindowsPath(r"\\HOST\SHARE\App.py"),
            "/srv/App.py",
        ),
        (
            PureWindowsPath(r"\\host\share"),
            PureWindowsPath(r"\\host\share2\App.py"),
            None,
        ),
        (PurePosixPath("/Project"), PurePosixPath("/project/App.py"), None),
        (PurePosixPath("/Project"), PurePosixPath("/Project2/App.py"), None),
        (PurePosixPath("/Project"), PurePosixPath("/Project/App.py"), "/srv/App.py"),
    ],
)
def test_component_matching_respects_source_conventions(root, path, expected):
    assert _translate_path(path, root, PurePosixPath("/srv")) == expected


@pytest.mark.parametrize(
    "root,filename,client_os,expected",
    [
        ("/client", "/client/pkg/../app.py", "UNIX", "/client/app.py"),
        (r"C:\Client", r"c:\client\pkg\..\app.py", "WINDOWS", r"C:\Client\app.py"),
        ("client", "client/pkg/../app.py", "UNIX", "client/app.py"),
        ("C:client", r"c:client\app.py", "WINDOWS", r"C:client\app.py"),
        (r"\client", r"\client\app.py", "WINDOWS", r"\client\app.py"),
    ],
)
def test_client_normalization_is_lexical(tmp_path, root, filename, client_os, expected):
    mapper = PathMapper(
        [{"localRoot": root, "remoteRoot": str(tmp_path)}], client_os=client_os
    )
    remote = str(tmp_path.resolve() / "app.py")
    assert mapper.local_to_remote(filename) == remote
    assert mapper.remote_to_local(remote) == expected


@pytest.mark.parametrize("client_os", ["UNIX", "WINDOWS"])
def test_relative_client_root_does_not_use_server_cwd(tmp_path, monkeypatch, client_os):
    monkeypatch.chdir(tmp_path)
    mapper = PathMapper(
        [{"localRoot": "client", "remoteRoot": "."}], client_os=client_os
    )
    assert mapper.local_to_remote("client/app.py") == str(tmp_path.resolve() / "app.py")
    assert mapper.local_to_remote(str(tmp_path / "client" / "app.py")) is None


@pytest.mark.parametrize("client_os", ["UNIX", "WINDOWS"])
@pytest.mark.parametrize(
    "root,filename",
    [(".", "../app.py"), ("..", "../../app.py")],
    ids=["current-root", "parent-root"],
)
def test_relative_client_root_does_not_match_parent_paths(
    tmp_path, client_os, root, filename
):
    mapper = PathMapper(
        [{"localRoot": root, "remoteRoot": str(tmp_path)}], client_os=client_os
    )
    assert mapper.local_to_remote(filename) is None


def test_client_paths_never_reach_filesystem_resolver(monkeypatch):
    calls = []

    def resolve_server(path):
        calls.append(path)
        assert path in ("server", "server-file")
        return str(
            PurePath(os.path.abspath("server")).joinpath(
                *(() if path == "server" else ("app.py",))
            )
        )

    monkeypatch.setattr(path_mapping, "_resolve_path", resolve_server)
    mapper = PathMapper([{"localRoot": "/nonexistent/client", "remoteRoot": "server"}])
    remote = mapper.local_to_remote("/nonexistent/client/app.py")
    assert remote == os.path.abspath(os.path.join("server", "app.py"))
    assert mapper.remote_to_local("server-file") == "/nonexistent/client/app.py"
    assert calls == ["server", "server-file"]


@pytest.mark.parametrize("client_os", ["WINDOWS", "WIN", "windows"])
def test_explicit_windows_conventions_override_root_inference(tmp_path, client_os):
    mapper = PathMapper(
        [{"localRoot": "/client", "remoteRoot": str(tmp_path)}], client_os=client_os
    )
    assert mapper.local_to_remote(r"\CLIENT\app.py") == str(
        tmp_path.resolve() / "app.py"
    )
    assert mapper.remote_to_local(str(tmp_path / "app.py")) == r"\client\app.py"


@pytest.mark.parametrize(
    "client_os,expected",
    [("UNIX", "//host/share/app.py"), ("WINDOWS", r"\\host\share\app.py")],
)
def test_ambiguous_double_slash_root_uses_client_setting(tmp_path, client_os, expected):
    mapper = PathMapper(
        [{"localRoot": "//host/share", "remoteRoot": str(tmp_path)}],
        client_os=client_os,
    )
    assert mapper.local_to_remote(expected) == str(tmp_path.resolve() / "app.py")
    assert mapper.remote_to_local(str(tmp_path / "app.py")) == expected


def test_ambiguous_roots_default_to_host_conventions(tmp_path):
    mapper = PathMapper([{"localRoot": "//host/share", "remoteRoot": str(tmp_path)}])
    assert mapper.remote_to_local(str(tmp_path / "app.py")) == str(
        PurePath("//host/share") / "app.py"
    )


def test_conflicting_client_roots_need_explicit_conventions(tmp_path):
    mappings = [
        {"localRoot": "/client", "remoteRoot": str(tmp_path / "a")},
        {"localRoot": r"C:\Client", "remoteRoot": str(tmp_path / "b")},
    ]
    with pytest.raises(ValueError, match="specify clientOS"):
        PathMapper(mappings)
    mapper = PathMapper(mappings, client_os="UNIX")
    assert mapper.local_to_remote("/client/app.py") == str(
        tmp_path.resolve() / "a" / "app.py"
    )


def test_invalid_client_os_is_reported():
    with pytest.raises(ValueError, match="Unsupported clientOS"):
        PathMapper([], client_os="invalid")


@pytest.mark.parametrize("nested_first", [False, True])
def test_overlapping_mappings_keep_configured_order(tmp_path, nested_first):
    mappings = [
        {"localRoot": "/client", "remoteRoot": str(tmp_path / "server")},
        {"localRoot": "/client/pkg", "remoteRoot": str(tmp_path / "server" / "nested")},
    ]
    if nested_first:
        mappings.reverse()
    mapper = PathMapper(mappings)
    server = tmp_path.resolve() / "server"
    expected_remote = server / ("nested" if nested_first else "pkg") / "app.py"
    assert mapper.local_to_remote("/client/pkg/app.py") == str(expected_remote)
    assert mapper.remote_to_local(str(server / "nested" / "app.py")) == (
        "/client/pkg/app.py" if nested_first else "/client/nested/app.py"
    )


def test_reverse_mapping_uses_first_client_alias(tmp_path):
    mapper = PathMapper(
        [
            {"localRoot": "/first", "remoteRoot": str(tmp_path)},
            {"localRoot": "/second", "remoteRoot": str(tmp_path)},
        ]
    )
    remote = str(tmp_path.resolve() / "app.py")
    assert mapper.local_to_remote("/second/app.py") == remote
    assert mapper.remote_to_local(remote) == "/first/app.py"


@pytest.mark.parametrize("local_root", ["/", "C:\\", "\\\\host\\share\\"])
def test_client_root_anchors_are_preserved(tmp_path, local_root):
    mapper = PathMapper([{"localRoot": local_root, "remoteRoot": str(tmp_path)}])
    assert mapper.local_to_remote(local_root) == str(tmp_path.resolve())
    assert mapper.remote_to_local(str(tmp_path)) == local_root


@pytest.mark.parametrize(
    "root,filename",
    [
        ("C:client", r"C:\client\app.py"),
        (r"\client", r"C:\client\app.py"),
        (r"C:\client", r"\client\app.py"),
    ],
)
def test_windows_client_paths_do_not_borrow_server_drive(tmp_path, root, filename):
    mapper = PathMapper(
        [{"localRoot": root, "remoteRoot": str(tmp_path)}], client_os="WINDOWS"
    )
    assert mapper.local_to_remote(filename) is None


@pytest.fixture
def mapping_adapter():
    from debugpy.server.adapters import Adapter
    from debugpy.server.frameworks.templates import TemplateLocations

    events = []
    adapter = Adapter.__new__(Adapter)
    adapter.channel = SimpleNamespace(
        name="path-mapping",
        stream=object(),
        send_event=lambda event, body=None: events.append((event, body)),
    )
    adapter._template_locations = TemplateLocations(adapter.channel)
    adapter._execution = SimpleNamespace(supports_data_breakpoints=False)
    adapter._tracer = SimpleNamespace(
        break_on_system_exit=None, cancel_main_thread_interrupt=lambda: None,
        _set_debugger_properties_locked=lambda properties: False,
        configure_debugger_properties=lambda properties: None,
        reset_session_events=lambda: None,
        _trace_paths={},
    )
    adapter._is_initialized = True
    adapter._start_request = None
    adapter._path_mapper = None
    yield adapter, events
    adapter._template_locations.close()


def mapping_request(adapter, command, arguments):
    request = messaging.Request(
        adapter.channel, 1, command, messaging.MessageDict(None, arguments)
    )
    request.arguments.message = request
    return request


@pytest.mark.parametrize("start_method", ["launch_request", "attach_request"])
@pytest.mark.parametrize(
    "settings,expected_root",
    [
        ({}, "/client"),
        ({"clientOS": "Windows"}, r"\client"),
        ({"debugOptions": ["WindowsClient"]}, r"\client"),
        ({"debugOptions": ["UnixClient"]}, "/client"),
        ({"clientOS": "UNIX", "debugOptions": ["WindowsClient"]}, "/client"),
        ({"clientOS": "WINDOWS", "debugOptions": ["UnixClient"]}, r"\client"),
        ({"debugOptions": ["WindowsClient", "UnixClient"]}, "/client"),
        ({"debugOptions": ["UnixClient", "WindowsClient"]}, r"\client"),
    ],
)
def test_session_selects_client_conventions(
    mapping_adapter, tmp_path, start_method, settings, expected_root
):
    adapter, events = mapping_adapter
    arguments = dict(
        settings,
        pathMappings=[{"localRoot": "/client", "remoteRoot": str(tmp_path)}],
    )
    request = mapping_request(adapter, start_method.split("_")[0], arguments)
    assert getattr(adapter, start_method)(request) == {}
    separator = "/" if expected_root.startswith("/") else "\\"
    assert adapter._path_mapper.remote_to_local(str(tmp_path / "app.py")) == (
        expected_root + separator + "app.py"
    )
    assert events == [("initialized", None)]


@pytest.mark.parametrize("new_mappings", [False, True])
def test_session_reset_does_not_leak_client_conventions(
    mapping_adapter, tmp_path, monkeypatch, new_mappings
):
    from debugpy.server import api
    from debugpy.server.adapters import Adapter

    adapter, _ = mapping_adapter
    mappings = [{"localRoot": "/client", "remoteRoot": str(tmp_path)}]
    adapter.attach_request(
        mapping_request(
            adapter, "attach", {"pathMappings": mappings, "clientOS": "WINDOWS"}
        )
    )
    assert (
        adapter._path_mapper.remote_to_local(str(tmp_path / "app.py"))
        == r"\client\app.py"
    )
    monkeypatch.setattr(Adapter, "connected_event", Event())
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(api._settrace, "called", True)
    adapter._reset_session_state()
    assert adapter._path_mapper is None

    adapter.initialize_request(mapping_request(adapter, "initialize", {}))
    arguments = {"pathMappings": mappings} if new_mappings else {}
    adapter.attach_request(mapping_request(adapter, "attach", arguments))
    if new_mappings:
        assert (
            adapter._path_mapper.remote_to_local(str(tmp_path / "app.py"))
            == "/client/app.py"
        )
    else:
        assert adapter._path_mapper is None


@pytest.mark.parametrize("client_os", [None, "invalid", "invalid{value}"])
def test_invalid_mapping_conventions_reject_start_request(
    mapping_adapter, tmp_path, client_os, monkeypatch
):
    adapter, events = mapping_adapter
    arguments = {
        "pathMappings": [
            {"localRoot": "/client", "remoteRoot": str(tmp_path / "a")},
            {"localRoot": r"C:\Client", "remoteRoot": str(tmp_path / "b")},
        ],
    }
    if client_os is not None:
        arguments["clientOS"] = client_os
    request = mapping_request(adapter, "attach", arguments)
    responses = []
    monkeypatch.setattr(request, "respond", responses.append)
    with pytest.raises(messaging.InvalidMessageError, match="clientOS"):
        adapter.attach_request(request)
    assert len(responses) == 1
    assert isinstance(responses[0], messaging.InvalidMessageError)
    assert adapter._start_request is None
    assert adapter._path_mapper is None
    assert events == []


@pytest.mark.parametrize("start_method", ["launch_request", "attach_request"])
@pytest.mark.parametrize("setting", [(), True, False])
def test_session_selects_symlink_policy(mapping_adapter, start_method, setting):
    adapter, events = mapping_adapter
    arguments = {} if setting == () else {"resolveSymlinks": setting}
    request = mapping_request(adapter, start_method.split("_")[0], arguments)
    assert getattr(adapter, start_method)(request) == {}
    assert (adapter._source_paths is None) is (setting is not False)
    assert events == [("initialized", None)]


@pytest.mark.parametrize("setting", ["false", None, 0, 1])
def test_invalid_symlink_policy_does_not_start_session(
    mapping_adapter, monkeypatch, setting
):
    adapter, events = mapping_adapter
    request = mapping_request(adapter, "attach", {"resolveSymlinks": setting})
    responses = []
    monkeypatch.setattr(request, "respond", responses.append)
    with pytest.raises(messaging.InvalidMessageError, match="resolveSymlinks"):
        adapter.attach_request(request)
    assert len(responses) == 1
    assert adapter._start_request is None
    assert adapter._source_paths is None
    assert events == []


@pytest.mark.parametrize("next_setting", [(), True, False])
def test_reattach_retires_symlink_aliases_and_source_references(
    mapping_adapter, tmp_path, monkeypatch, next_setting
):
    from debugpy.server import api
    from debugpy.server.adapters import Adapter
    from debugpy.server.tracing import Source

    adapter, _ = mapping_adapter
    adapter.attach_request(
        mapping_request(
            adapter,
            "attach",
            {
                "resolveSymlinks": False,
                "pathMappings": [
                    {"localRoot": "/old", "remoteRoot": str(tmp_path / "mapped")}
                ],
            },
        )
    )
    runtime = Source(str(tmp_path / "app.py"))
    sources = adapter._sources
    reference = sources.source(runtime)["sourceReference"]
    adapter._source_paths.register_client(runtime, runtime.path)
    assert sources.resolve(reference) == runtime

    monkeypatch.setattr(Adapter, "connected_event", Event())
    monkeypatch.setattr(Adapter, "instance", adapter)
    monkeypatch.setattr(api._settrace, "called", True)
    adapter._reset_session_state()
    assert adapter._source_paths is None
    assert adapter._sources is None
    with pytest.raises(ValueError, match="Unknown sourceReference"):
        sources.resolve(reference)

    adapter.initialize_request(mapping_request(adapter, "initialize", {}))
    arguments = {} if next_setting == () else {"resolveSymlinks": next_setting}
    adapter.attach_request(mapping_request(adapter, "attach", arguments))
    assert (adapter._source_paths is None) is (next_setting is not False)
    with pytest.raises(ValueError, match="Unknown sourceReference"):
        adapter._sources.resolve(reference)
    assert adapter._sources.source(runtime)["sourceReference"] != reference
    if next_setting is False:
        assert adapter._source_paths.source(runtime) == {"path": runtime.logical_path}
