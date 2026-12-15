# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import gc
import linecache
from weakref import ref

import pytest

from debugpy.server.frameworks.template_sources import TemplateSources
from debugpy.server.source_code import SourceUnavailable
from debugpy.server.sources import SourceRegistry
from debugpy.server.tracing import Source


class Template:
    def __eq__(self, other):
        pytest.fail("Template ownership must use identity, not application equality")

    def __hash__(self):
        pytest.fail("Template ownership must not hash the application object")


def test_same_name_templates_and_python_have_independent_references(monkeypatch):
    providers = TemplateSources()
    registry = SourceRegistry(templates=providers)
    name = "<template>"
    template = Template()
    other = Template()
    first = providers.register(template, filename=None, display_name=name, text="")
    second = providers.register(
        other, filename=None, display_name=name, text="original"
    )
    monkeypatch.setitem(linecache.cache, name, (7, None, ["python\n"], name))
    observe = registry.source_observer()
    first_state = observe(first)
    first_ref = first_state["sourceReference"]
    second_ref = observe(second)["sourceReference"]
    python_ref = observe(Source(name))["sourceReference"]
    assert first_state == {"name": name, "sourceReference": first_ref}
    assert len({first_ref, second_ref, python_ref}) == 3
    assert registry.content(first_ref) == ("", "text/plain")
    assert registry.content(second_ref) == ("original", "text/plain")
    assert registry.content(python_ref) == ("python\n", None)

    registry.drain_events()
    weak_template = ref(template)
    del template
    gc.collect()
    assert weak_template() is None
    registry.refresh()
    assert registry.drain_events() == [{"reason": "removed", "source": first_state}]
    with pytest.raises(SourceUnavailable):
        registry.content(first_ref)
    assert registry.content(second_ref) == ("original", "text/plain")


def test_file_template_fallback_ignores_out_of_order_compilation(tmp_path, monkeypatch):
    providers = TemplateSources()
    registry = SourceRegistry(templates=providers)
    path = tmp_path / "template.HTM"
    path.write_bytes(b"first\r\n\r\n")
    filename = str(path)
    monkeypatch.setitem(linecache.cache, filename, (7, None, ["python\n"], filename))

    def register(text, generation):
        return providers.register(
            Template(),
            filename=filename,
            display_name="logical-name",
            text=text,
            generation=generation,
        )

    source = register("first\n\n", 1)
    assert "sourceReference" not in registry.source(source)
    path.unlink()
    state = registry.source(source)
    reference = state["sourceReference"]
    assert registry.content(reference) == ("first\n\n", "text/html")
    registry.drain_events()
    register("new\r\n\r\n", 3)
    register("older callback", 2)
    registry.refresh()
    assert registry.content(reference) == ("new\r\n\r\n", "text/html")
    assert registry.drain_events() == [{"reason": "changed", "source": state}]
    path.write_bytes(b"<b>disk</b>\r\n")
    registry.refresh()
    assert registry.content(reference) == ("<b>disk</b>\r\n", "text/html")


@pytest.mark.parametrize("observed_before_deletion", [False, True])
def test_deleted_relative_template_retains_canonical_path(
    tmp_path, monkeypatch, observed_before_deletion
):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "report.html"
    path.write_text("original", encoding="utf-8")
    providers = TemplateSources()
    registry = SourceRegistry(templates=providers)
    template = Template()
    source = providers.register(
        template, filename=path.name, display_name=path.name, text="original"
    )
    if observed_before_deletion:
        assert registry.source(source) == {"path": str(path.resolve())}

    path.unlink()
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    monkeypatch.chdir(other_dir)
    other_path = other_dir / path.name
    other_path.write_text("other", encoding="utf-8")
    other_template = Template()
    other_source = providers.register(
        other_template, filename=path.name, display_name=path.name, text="other"
    )
    assert registry.source(other_source) == {"path": str(other_path.resolve())}

    observed = providers.register(
        template, filename=path.name, display_name=path.name, text="original"
    )
    assert observed == source

    registry.refresh()
    state = registry.source(source)
    reference = state["sourceReference"]
    assert state["path"] == str(path.resolve())
    assert registry.content(reference) == ("original", "text/html")

    other_path.unlink()
    other_reference = registry.source(other_source)["sourceReference"]
    assert other_reference != reference
    assert registry.content(other_reference) == ("other", "text/html")

    path.write_text("replacement", encoding="utf-8")
    registry.refresh()
    assert registry.source(source) == state
    assert registry.content(reference) == ("replacement", "text/html")
    assert registry.content(other_reference) == ("other", "text/html")
