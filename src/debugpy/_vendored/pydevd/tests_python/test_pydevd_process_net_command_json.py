import pytest


def test_on_scopes_request_with_valid_frame_id():
    from _pydevd_bundle._debug_adapter import pydevd_schema, pydevd_base_schema
    from _pydevd_bundle.pydevd_process_net_command_json import PyDevJsonCommandProcessor

    processor = PyDevJsonCommandProcessor(pydevd_base_schema.from_json)
    request = pydevd_schema.ScopesRequest(pydevd_schema.ScopesArguments(frameId=1))

    result = processor.on_scopes_request(None, request)
    response = result.as_dict

    assert response["success"] is True
    scopes = response["body"]["scopes"]
    assert len(scopes) == 2
    assert scopes[0]["name"] == "Locals"
    assert scopes[0]["presentationHint"] == "locals"
    assert scopes[1]["name"] == "Globals"


def test_on_scopes_request_with_invalid_frame_id():
    from _pydevd_bundle._debug_adapter import pydevd_schema, pydevd_base_schema
    from _pydevd_bundle.pydevd_process_net_command_json import PyDevJsonCommandProcessor

    processor = PyDevJsonCommandProcessor(pydevd_base_schema.from_json)
    request = pydevd_schema.ScopesRequest(
        pydevd_schema.ScopesArguments(frameId="not_a_number")
    )

    result = processor.on_scopes_request(None, request)
    response = result.as_dict

    assert response["success"] is True
    assert response["body"]["scopes"] == []


@pytest.mark.parametrize(
    "source, encoding",
    [
        ('msg = "café 汉字"\n', "utf-8"),
        ('# coding: cp1252\nmsg = "Ã©"\n', "cp1252"),
    ],
)
def test_on_source_request_uses_source_encoding(tmpdir, monkeypatch, source, encoding):
    import pydevd_file_utils
    from _pydevd_bundle._debug_adapter import pydevd_base_schema, pydevd_schema
    from _pydevd_bundle.pydevd_process_net_command_json import PyDevJsonCommandProcessor

    path = tmpdir.join("source.py")
    path.write_binary(source.encode(encoding))
    monkeypatch.setitem(pydevd_file_utils._source_reference_to_server_filename, 1, str(path))

    processor = PyDevJsonCommandProcessor(pydevd_base_schema.from_json)
    request = pydevd_schema.SourceRequest(pydevd_schema.SourceArguments(sourceReference=1))

    result = processor.on_source_request(None, request)
    response = result.as_dict

    assert response["success"] is True
    assert response["body"]["content"] == source
