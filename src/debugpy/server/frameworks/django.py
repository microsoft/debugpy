# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Django template debugging support.

Provides:
- Synthetic stack frames for template exceptions (TemplateSyntaxError)
- Template breakpoints via monkey-patching Django's template rendering
"""

from __future__ import annotations

from debugpy.common import log
from debugpy.server.frameworks.template_sources import TemplateSources
from debugpy.server.frameworks.templates import WeakIdentityDictionary
from debugpy.server.tracing import (
    Breakpoint,
    Source,
    SyntheticStackFrame,
)
from debugpy.server.tracing._state import _cvar, defer_until_unlocked
from debugpy.server.tracing.stepping import TemplateLocation


def _is_django_template_exception(exc):
    """Check if an exception is a Django template exception."""
    exc_type = type(exc)
    module = getattr(exc_type, "__module__", "") or ""
    name = exc_type.__qualname__
    return module.startswith("django.template") and "TemplateSyntaxError" in name


def _get_template_debug_info(exc):
    """Extract template file path and line number from a Django template exception.

    Django template exceptions carry a ``template_debug`` dict with keys:
    ``name`` (template file path), ``line`` (1-based line number), ``message``, etc.

    Returns (path, line) or None if not extractable.
    """
    debug_info = getattr(exc, "template_debug", None)
    if debug_info and isinstance(debug_info, dict):
        path = debug_info.get("name")
        line = debug_info.get("line")
        if path and line:
            return str(path), int(line)
    return None


class DjangoFramework:
    """Django template debugging integration."""

    def __init__(self, adapter):
        self._adapter = adapter
        self._locations = adapter._template_locations
        template_sources = getattr(adapter, "_template_sources", None)
        self._template_sources = (
            template_sources if template_sources is not None else TemplateSources()
        )
        self._observed_templates: WeakIdentityDictionary[
            tuple[int, bool]
        ] = WeakIdentityDictionary()
        self._executed_nodes: WeakIdentityDictionary[None] = WeakIdentityDictionary()
        self._runtime_locations: WeakIdentityDictionary[
            tuple[Source, int, int, bool]
        ] = WeakIdentityDictionary()
        self._patches = []
        self._active = True
        self._handled_exceptions: WeakIdentityDictionary[bool] = WeakIdentityDictionary()

    def activate(self):
        """Activate Django template debugging."""
        try:
            self._patch_template_rendering()
        except ImportError:
            log.info("Django not importable; template debugging unavailable.")
        except Exception:
            log.swallow_exception("Failed to patch Django template rendering")

    def deactivate(self):
        with Breakpoint.changing():
            self._active = False
            for owner, name, original, patched in reversed(self._patches):
                if getattr(owner, name) is patched:
                    setattr(owner, name, original)
            self._patches.clear()
            self._observed_templates.clear()
            self._executed_nodes.clear()
            self._runtime_locations.clear()
            self._handled_exceptions.clear()

    def on_exception(self, exc, thread, python_frame, traceback):
        """Handle a Django template exception by creating a synthetic frame.

        Returns True if a synthetic frame was created.  Returns False for
        duplicate RAISE events of the same exception (as it propagates up
        the stack) so they fall through to normal library-frame filtering.
        """
        if not self._active or not _is_django_template_exception(exc):
            return False

        info = _get_template_debug_info(exc)
        if info is None:
            return False

        if exc in self._handled_exceptions:
            return False
        self._handled_exceptions[exc] = True

        path, line = info
        exc_name = type(exc).__qualname__
        frame_name = f"Django {exc_name}"

        log.info(
            "Django template exception: {0} at {1}:{2}", exc_name, path, line
        )

        source = self._exception_source(exc, path, python_frame, traceback)
        sf = SyntheticStackFrame(thread, source, line, frame_name)
        thread.synthetic_frames.append(sf)
        return True

    def _exception_source(self, exc, path, python_frame, traceback):
        from django.template import base

        # Django annotates the exception before reraising inside compile_nodelist.
        # The wrapper has not caught it yet when the debugger stops there.
        def find(frame):
            if frame.f_globals is not vars(base):
                return None
            if frame.f_code.co_name == "compile_nodelist":
                template = frame.f_locals.get("self")
            elif frame.f_code.co_name == "render_annotated":
                node = getattr(exc, "_culprit_node", None)
                origin = getattr(node, "origin", None)
                context = frame.f_locals.get("context")
                template = getattr(getattr(context, "render_context", None), "template", None)
                if not isinstance(template, base.Template) or self._template_origin(template) is not origin:
                    return None
            else:
                return None
            if isinstance(template, base.Template):
                origin = self._template_origin(template)
                if self._origin_name(origin) == path:
                    return self._register_source(template, origin, generation=0)
            return None

        if python_frame is not None:
            source = find(python_frame)
            if source is not None:
                return source
        while traceback is not None:
            source = find(traceback.tb_frame)
            if source is not None:
                return source
            traceback = traceback.tb_next
        return self._template_sources.register_exception(
            exc, name=path, filename=path, text=None
        )

    @staticmethod
    def _template_origin(template):
        return object.__getattribute__(template, "__dict__").get("origin")

    @staticmethod
    def _origin_name(origin):
        if origin is not None:
            name = object.__getattribute__(origin, "__dict__").get("name")
            if isinstance(name, str):
                return str.__str__(name)
        return None

    def _register_source(self, template, origin, *, generation):
        name = self._origin_name(origin) or "<unknown source>"
        filename = None if name.startswith("<") and name.endswith(">") else name
        text = object.__getattribute__(template, "__dict__").get("source")
        if not isinstance(text, str) and origin is not None:
            known = self._template_sources.source_for_origin(origin)
            if known is not None:
                return known
        return self._template_sources.register(
            template, filename=filename, display_name=name,
            text=str.__str__(text) if isinstance(text, str) else None,
            generation=generation, origin=origin,
        )

    def _patch_template_rendering(self):
        """Monkey-patch Django's Node.render_annotated to intercept template rendering.

        In Django 6.0+, NodeList.render_node was removed.  Instead, nodes are
        rendered via ``node.render_annotated(context)`` called directly from
        ``NodeList.render``.  We monkey-patch ``Node.render_annotated`` to check
        for template breakpoints before each node renders.
        """
        if self._patches:
            return

        from django.template import base

        Node, Template = base.Node, base.Template

        original = Node.render_annotated
        framework = self

        def patched_render_annotated(node_self, context):
            framework._on_render_node(node_self, context)
            return original(node_self, context)

        original_compile = Template.compile_nodelist

        def patched_compile(template_self):
            result = original_compile(template_self)
            # Template.__init__ has not assigned template_self.nodelist yet.
            framework._on_template_compiled(template_self, result)
            return result

        original_render = Template._render

        def patched_render(template_self, context):
            framework._on_template_render(template_self)
            return original_render(template_self, context)

        self._patches = [
            (Node, "render_annotated", original, patched_render_annotated),
            (Template, "compile_nodelist", original_compile, patched_compile),
            (Template, "_render", original_render, patched_render),
        ]
        partial_template = getattr(base, "PartialTemplate", None)
        if partial_template is not None:
            original_partial_render = partial_template._render

            def patched_partial_render(template_self, context):
                framework._on_template_render(template_self, complete=False)
                return original_partial_render(template_self, context)

            self._patches.append(
                (
                    partial_template,
                    "_render",
                    original_partial_render,
                    patched_partial_render,
                )
            )
        for owner, name, _, patched in self._patches:
            setattr(owner, name, patched)
        log.info("Django template rendering patched for debugging.")

    def _on_template_compiled(
        self, template, nodelist, *, generation=None, complete=True
    ):
        """Record locations from the loaded node tree, never from source text."""
        if not self._active:
            return
        if generation is None:
            generation = self._locations.next_generation() if complete else 0
        if defer_until_unlocked(
            self._on_template_compiled,
            template,
            nodelist,
            generation=generation,
            complete=complete,
        ):
            return
        with Breakpoint.changing():
            if not self._active or not self._locations.active:
                return

            origin = self._template_origin(template)
            source = self._register_source(template, origin, generation=generation)

            def source_for_origin(node_origin):
                if node_origin is origin:
                    return source
                known = self._template_sources.source_for_origin(node_origin)
                if known is not None:
                    return known
                name = self._origin_name(node_origin)
                if name is not None and not (name.startswith("<") and name.endswith(">")):
                    return Source(name)
                return None

            overrides = []

            def observe_override(node, source, line):
                overrides.append((node, source, line))
                return node in self._executed_nodes

            admitted_sources = set()
            for source, lines in _executable_locations(
                template, nodelist, source_for_origin=source_for_origin,
                on_override=observe_override,
            ).items():
                if self._locations.record(
                    source, lines, generation=generation, complete=complete
                ):
                    admitted_sources.add(source)
            for node, source, line in overrides:
                if source not in admitted_sources:
                    continue
                previous = self._runtime_locations.get(node)
                if (
                    previous is None
                    or generation > previous[2]
                    or (generation == previous[2] and (complete or not previous[3]))
                ):
                    self._runtime_locations[node] = (source, line, generation, complete)
            self._observed_templates[template] = (generation, complete)
            if complete:
                for partial in getattr(template, "extra_data", {}).get(
                    "partials", {}
                ).values():
                    self._observed_templates[partial] = (generation, True)

    def _on_template_render(self, template, *, complete=True):
        # Also observe objects compiled before activation, including parents and
        # includes. Do not load other templates merely to validate breakpoints.
        if not self._active or defer_until_unlocked(
            self._on_template_render, template, complete=complete
        ):
            return
        with Breakpoint.changing():
            if (
                self._active
                and self._locations.active
                and template not in self._observed_templates
            ):
                self._on_template_compiled(
                    template, template.nodelist, generation=0, complete=complete
                )

    def _on_node_executed(self, node):
        if not self._active:
            return
        from django.template.base import Node

        if (
            type(node).render_annotated is Node.render_annotated
            and node not in self._runtime_locations
        ):
            return
        if defer_until_unlocked(self._on_node_executed, node):
            return
        with Breakpoint.changing():
            if not self._active or not self._locations.active:
                return
            # Keep the proof independently of compilation: a render can precede
            # its deferred authoritative observation.
            self._executed_nodes[node] = None
            location = self._runtime_locations.get(node)
            if location is not None:
                source, line, generation, complete = location
                self._locations.confirm(
                    source, line, generation=generation, complete=complete
                )

    def _on_render_node(self, node, context):
        """Called before each template node renders.  Checks for breakpoints."""
        if not self._active:
            return
        self._on_node_executed(node)
        # Rendering inside a breakpoint expression must not suspend or acquire
        # the change lock. Its template observation is drained after evaluation.
        if not self._active or _cvar._is_owned() or not self._locations.active:
            return
        from django.template.defaulttags import CommentNode

        # A comment can share a line with an executable node. Line membership
        # alone must not turn its hook entry into another execution occurrence.
        if isinstance(node, CommentNode):
            return
        token = getattr(node, "token", None)
        if token is None:
            return

        line = getattr(token, "lineno", None)
        if line is None:
            return

        # Get the template path — try node.origin first, then context
        origin = getattr(node, "origin", None)
        if origin is None:
            template = getattr(context, "template", None)
            if template is not None:
                origin = getattr(template, "origin", None)
        if origin is None:
            return
        template_path = self._origin_name(origin)
        if not template_path:
            return

        if template_path.startswith("<") and template_path.endswith(">"):
            template = getattr(getattr(context, "render_context", None), "template", None)
            if template is None or self._template_origin(template) is not origin:
                return
            source = self._template_sources.source_for_template(template)
            if source is None:
                return
        else:
            source = self._template_sources.source_for_origin(origin)
            if source is None:
                source = Source(template_path)
        executable = self._locations.get(source)
        if executable is not None and executable.complete and line not in executable:
            return
        bps = [
            bp for bp in Breakpoint.at(source, line) if bp.is_enabled and bp.verified
        ]
        from debugpy.server.tracing.tracer import tracer

        if tracer.is_dispatching_gui_events():
            return
        thread = tracer._this_thread()
        if thread is None or not thread.is_traced:
            return

        import sys
        from django.template.base import NodeList

        python_frame = sys._getframe(0)
        invocation = python_frame.f_back
        while invocation is not None:
            if invocation.f_code is NodeList.render.__code__:
                break
            invocation = invocation.f_back
        if invocation is None:
            return
        if tracer.is_trace_excluded(source.path):
            return
        location = TemplateLocation(
            invocation, source, line, occurrence=object()
        )
        with _cvar:
            candidate_step = tracer._step_manager.get_step(thread)
            is_step = tracer._step_manager.check_step_completion(
                thread, python_frame, location, consume=False
            )
        if not bps and not is_step:
            return

        # Flatten the Django context to get template variables
        try:
            variables = context.flatten()
        except Exception:
            variables = {}

        log.info(
            "Django template stop at {0}:{1}", template_path, line
        )

        sf = SyntheticStackFrame(
            thread, source, line, "Django Template", variables,
            template_location=location,
        )
        thread.synthetic_frames.append(sf)
        for bp in bps:
            bp.hit_count += 1

        stop_token = tracer._begin_stop(
            thread, "breakpoint" if bps else "step", bps, python_frame=python_frame,
            trace_path=source.path,
            expected_step=candidate_step if is_step and not bps else None,
        )
        if stop_token is None:
            tracer._discard_prepared_frames(thread, [sf])
        tracer._suspend_this_thread(python_frame, stop_token)


def _executable_locations(
    template, nodelist, *, source_for_origin, on_override=None,
) -> dict[Source, set[int]]:
    from django.template.base import Node
    from django.template.defaulttags import CommentNode
    from django.template.loader_tags import ExtendsNode

    origin = getattr(template, "origin", None)
    source = source_for_origin(origin)
    locations = {source: set()} if source is not None else {}
    seen = set()

    def visit(nodes):
        for node in nodes:
            if id(node) in seen:
                continue
            seen.add(id(node))
            node_origin = getattr(node, "origin", None) or origin
            line = getattr(getattr(node, "token", None), "lineno", None)
            source = source_for_origin(node_origin)
            if source is not None and line and not isinstance(node, CommentNode):
                lines = locations.setdefault(source, set())
                hooked = type(node).render_annotated is Node.render_annotated
                # Overrides may bypass the hook or delegate to it. Only an
                # actual hook entry establishes their executable location.
                if not hooked and on_override is not None:
                    hooked = on_override(node, source, line)
                if hooked:
                    lines.add(line)

            if isinstance(node, ExtendsNode):
                # Inherited blocks render their bodies, not the child block's
                # header or the extends node's unrelated siblings.
                for block in node.blocks.values():
                    visit(block.nodelist)
            else:
                for attr in node.child_nodelists:
                    visit(getattr(node, attr, ()))

    visit(nodelist)
    # ExtendsNode skips non-block siblings, but their partial definitions still
    # compile independently callable bodies in the template's extra data.
    for partial in getattr(template, "extra_data", {}).get("partials", {}).values():
        visit(partial.nodelist)
    return locations
