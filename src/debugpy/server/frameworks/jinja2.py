# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Jinja2/Flask template debugging support.

Jinja2 uses template filenames but generated Python line numbers in its code.
The same loaded-code bindings drive breakpoint validation and runtime matching.

This module provides:
- Template breakpoint verification (sends "breakpoint changed" events)
- Synthetic stack frames with template variable context for breakpoint hits
"""

from __future__ import annotations

import dis
from types import CodeType

from debugpy.common import log
from debugpy.server.frameworks.template_sources import TemplateSources
from debugpy.server.frameworks.templates import WeakIdentityDictionary
from debugpy.server.tracing import (
    Breakpoint,
    Source,
    SyntheticStackFrame,
)
from debugpy.server.tracing.pycompat import instruction_line
from debugpy.server.tracing.stepping import TemplateLocation
from debugpy.server.tracing._state import _cvar, defer_until_unlocked


def _is_jinja2_template_exception(exc):
    """Check if an exception is a Jinja2 template exception."""
    exc_type = type(exc)
    module = getattr(exc_type, "__module__", "") or ""
    name = exc_type.__qualname__
    return (
        module.startswith("jinja2.exceptions")
        and "TemplateSyntaxError" in name
    )


class _TemplateBinding:
    def __init__(self, template, source: Source | None = None):
        self.source = source if source is not None else Source(str(template.filename))
        self.lines_by_code: dict[CodeType, dict[int, int]] = {}
        debug_lines = {
            generated: original for original, generated in template.debug_info
        }
        function_entries = {}

        def collect(code):
            if code in self.lines_by_code:
                return
            # Generated functions have a separate def line, which does not
            # receive a LINE event when entering the function itself.
            executable = {
                line for _, line in dis.findlinestarts(code)
                if line is not None and line > code.co_firstlineno
            }
            entries = self._delegation_entries(code)
            self.lines_by_code[code] = {
                entries.get(generated, generated): original
                for generated, original in debug_lines.items()
                if generated in executable
            }
            locations = self.lines_by_code[code]
            for definition, invocation in self._caller_sites(code):
                original = locations.get(definition)
                if original is not None and locations.get(invocation) == original:
                    del locations[definition]
            if code.co_firstlineno in debug_lines and executable:
                function_entries[code] = (
                    min(executable), debug_lines[code.co_firstlineno]
                )
            for constant in code.co_consts:
                if isinstance(constant, CodeType):
                    collect(constant)

        collect(template.root_render_func.__code__)
        for block in template.blocks.values():
            collect(block.__code__)
        bound_lines = {
            line for lines in self.lines_by_code.values() for line in lines.values()
        }
        # Inherited block headers can map only to the generated def statement.
        # Bind their callable entry unless a call site already binds that header.
        for code, (entry, original) in function_entries.items():
            if original not in bound_lines:
                self.lines_by_code[code][entry] = original
                bound_lines.add(original)
        self.executable_lines = frozenset(bound_lines)

    @staticmethod
    def _caller_sites(code):
        # Both named macros and call blocks generate a function named "macro".
        # Call blocks assign the wrapper to "caller", then invoke it on the next
        # generated line. Match that specific invocation: another call block can
        # share the template line without executing on the same control-flow path.
        if "caller" not in code.co_varnames and "caller" not in code.co_cellvars:
            return
        definition = assignment_line = None
        line = code.co_firstlineno
        for instruction in dis.get_instructions(code):
            line = instruction_line(instruction, line)
            if assignment_line is not None and line != assignment_line:
                yield definition, line
                definition = assignment_line = None
            if isinstance(instruction.argval, CodeType):
                nested = instruction.argval
                definition = (
                    nested.co_firstlineno if nested.co_name == "macro" else None
                )
            elif instruction.opname in ("STORE_FAST", "STORE_DEREF"):
                if instruction.argval == "caller" and definition is not None:
                    assignment_line = line
                elif instruction.argval != "macro":
                    definition = None

    @staticmethod
    def _delegation_entries(code):
        # Async block anchors point at "async for event in gen", which runs
        # once per output chunk. Bind its generator setup instead, once per
        # block invocation. Actual template loops use l_<depth>_<name> targets.
        entries = {}
        if "event" not in code.co_varnames:
            return entries
        line = code.co_firstlineno
        generator_line = iterator_line = None
        for instruction in dis.get_instructions(code):
            line = instruction_line(instruction, line)
            if instruction.opname == "GET_AITER":
                iterator_line = line
            elif instruction.opname == "STORE_FAST":
                if instruction.argval == "gen":
                    generator_line = line
                elif (
                    instruction.argval == "event"
                    and generator_line is not None
                    and iterator_line is not None
                ):
                    entries[iterator_line] = generator_line
                    iterator_line = None
        return entries


class Jinja2Framework:
    """Jinja2/Flask template debugging integration."""

    def __init__(self, adapter):
        self._adapter = adapter
        self._locations = adapter._template_locations
        template_sources = getattr(adapter, "_template_sources", None)
        self._template_sources = (
            template_sources if template_sources is not None else TemplateSources()
        )
        self._templates: WeakIdentityDictionary[_TemplateBinding] = WeakIdentityDictionary()
        self._compiled_sources: WeakIdentityDictionary[tuple[str, int]] = (
            WeakIdentityDictionary()
        )
        self._patches = []
        self._active = True
        self._handled_exceptions: WeakIdentityDictionary[bool] = WeakIdentityDictionary()

    def activate(self):
        """Activate Jinja2 template debugging."""
        try:
            self._patch_environment()
        except ImportError:
            self.deactivate()
            log.info("Jinja2 not importable; template debugging unavailable.")
        except Exception:
            self.deactivate()
            log.swallow_exception("Failed to patch Jinja2 environment")

    def deactivate(self):
        with Breakpoint.changing():
            self._active = False
            for owner, name, original, patched in reversed(self._patches):
                if vars(owner).get(name) is patched:
                    setattr(owner, name, original)
            self._patches.clear()
            self._templates.clear()
            self._compiled_sources.clear()
            self._handled_exceptions.clear()

    def on_exception(self, exc, thread, python_frame, traceback):
        """Use template coordinates even before Jinja rewrites a traceback."""
        if not self._active:
            return False
        if _is_jinja2_template_exception(exc):
            if exc in self._handled_exceptions:
                return False
            filename = getattr(exc, "filename", None)
            line = getattr(exc, "lineno", None)
            if not line:
                return False
            text = getattr(exc, "source", None)
            if not isinstance(text, str) and (not filename or filename.startswith("<")):
                # The compiler supplies the original text at reraising.
                return False
            source = self._template_sources.register_exception(
                exc,
                name=filename or getattr(exc, "name", None) or "<template>",
                text=str.__str__(text) if isinstance(text, str) else None,
                filename=filename,
            )
            self._handled_exceptions[exc] = True
            return self._exception_frame(exc, thread, source, line)

        location = self._runtime_exception_location(python_frame, traceback)
        if location is None:
            return False
        try:
            if exc in self._handled_exceptions:
                return False
            self._handled_exceptions[exc] = True
        except TypeError:
            # Some built-in exceptions cannot be weakly referenced.
            pass
        source, line = location
        return self._exception_frame(exc, thread, source, line)

    def _runtime_exception_location(self, python_frame, traceback):
        from jinja2 import Template

        location = None
        while traceback is not None:
            frame = traceback.tb_frame
            line = traceback.tb_lineno
            source = self._template_sources.source_for_code(frame.f_code)
            if source is not None:
                location = source, line
            else:
                template = frame.f_globals.get("__jinja_template__")
                if isinstance(template, Template):
                    binding = self._on_template_loaded(template, generation=0)
                    if binding is not None:
                        location = binding.source, template.get_corresponding_lineno(line)
            traceback = traceback.tb_next
        if location is None and python_frame is not None:
            template = python_frame.f_globals.get("__jinja_template__")
            if isinstance(template, Template):
                binding = self._on_template_loaded(template, generation=0)
                if binding is not None:
                    location = binding.source, template.get_corresponding_lineno(
                        python_frame.f_lineno
                    )
        return location

    @staticmethod
    def _exception_frame(exc, thread, source, line):
        name = f"Jinja2 {type(exc).__qualname__}"
        thread.synthetic_frames.append(SyntheticStackFrame(thread, source, line, name))
        return True

    def _patch_environment(self):
        """Monkey-patch Jinja2's Environment to intercept template loading."""
        if self._patches:
            return

        from jinja2 import Environment, Template, TemplateSyntaxError
        import jinja2.debug as jinja_debug

        original_get_template = Environment.get_template
        original_load = Environment._load_template
        original_compile = Environment.compile
        original_from_namespace = vars(Template)["_from_namespace"]
        original_fake_traceback = getattr(jinja_debug, "fake_traceback", None)
        framework = self

        def patched_compile(
            env_self, source, name=None, filename=None, raw=False, defer_init=False
        ):
            generation = self._locations.next_generation() if self._active else 0
            code = original_compile(env_self, source, name, filename, raw, defer_init)
            if self._active and isinstance(code, CodeType) and isinstance(source, str):
                # The root function survives Template._from_namespace; the
                # module code may have been discarded before it is observed.
                for value in code.co_consts:
                    if isinstance(value, CodeType) and value.co_name == "root":
                        self._compiled_sources[value] = (str.__str__(source), generation)
                        break
            return code

        def patched_get_template(env_self, *args, **kwargs):
            template = original_get_template(env_self, *args, **kwargs)
            framework._on_template_loaded(template, generation=0)
            return template

        def patched_load(env_self, *args, **kwargs):
            template = original_load(env_self, *args, **kwargs)
            framework._on_template_loaded(template, generation=0)
            return template

        def patched_from_namespace(cls, *args, **kwargs):
            template = original_from_namespace.__get__(None, cls)(*args, **kwargs)
            framework._on_template_loaded(template)
            return template

        def patched_fake_traceback(exc_value, tb, filename, lineno):
            assert original_fake_traceback is not None
            fake = original_fake_traceback(exc_value, tb, filename, lineno)
            if not self._active:
                return fake
            source = None
            if tb is not None:
                template = tb.tb_frame.f_globals.get("__jinja_template__")
                if isinstance(template, Template):
                    source = self._template_sources.source_for_template(template)
                    if source is None:
                        source = self._register_source(template, generation=0)
            elif isinstance(exc_value, TemplateSyntaxError) and isinstance(exc_value.source, str):
                name = exc_value.filename or exc_value.name or "<template>"
                source = self._template_sources.register_exception(
                    exc_value, name=name, text=str.__str__(exc_value.source),
                    filename=exc_value.filename,
                )
            if source is not None:
                self._template_sources.map_code(fake.tb_frame.f_code, source)
            return fake

        self._patches = [
            (Environment, "compile", original_compile, patched_compile),
            (Environment, "get_template", original_get_template, patched_get_template),
            (Environment, "_load_template", original_load, patched_load),
            (Template, "_from_namespace", original_from_namespace,
             classmethod(patched_from_namespace)),
        ]
        if original_fake_traceback is not None:
            self._patches.append(
                (jinja_debug, "fake_traceback", original_fake_traceback, patched_fake_traceback)
            )
        for owner, name, _, patched in self._patches:
            setattr(owner, name, patched)
        log.info("Jinja2 environment patched for template debugging.")

    def _register_source(self, template, *, generation):
        filename = getattr(template, "filename", None)
        if isinstance(filename, str):
            filename = str.__str__(filename)
        else:
            filename = None
        name = getattr(template, "name", None)
        if isinstance(name, str):
            name = str.__str__(name)
        else:
            name = filename or "<template>"
        if filename is not None and filename.startswith("<") and filename.endswith(">"):
            filename = None
        captured = self._compiled_sources.get(template.root_render_func.__code__)
        text, generation = (None, generation) if captured is None else captured
        return self._template_sources.register(
            template, filename=filename, display_name=name, text=text, generation=generation
        )

    def _on_template_loaded(self, template, *, generation=None):
        """Observe loaded code without retaining the template or reading source."""
        if not self._active:
            return None
        if generation is None:
            generation = self._locations.next_generation()
        if defer_until_unlocked(
            self._on_template_loaded, template, generation=generation
        ):
            return None
        with Breakpoint.changing():
            if not self._active or not self._locations.active:
                return None
            binding = self._templates.get(template)
            first_observation = binding is None
            if binding is None:
                source = self._register_source(template, generation=generation)
                binding = _TemplateBinding(template, source)
                self._templates[template] = binding
            if first_observation or generation > 0:
                self._locations.record(
                    binding.source, binding.executable_lines, generation=generation
                )
            return binding

    def breakpoint_location(self, python_frame, line):
        """Return None for Python, or a template source and optional bound line."""
        if not self._active:
            return None
        namespace = python_frame.f_globals
        template = namespace.get("__jinja_template__")
        caller = getattr(python_frame, "f_back", None)
        is_setup = (
            python_frame.f_code.co_name == "<module>"
            and caller is not None
            and caller.f_code.co_name == "from_code"
        )
        if template is None and not is_setup:
            return None
        from jinja2 import Template, environment

        if is_setup:
            # Setup precedes __jinja_template__. Identify Jinja's actual exec,
            # including cached constructors and wrappers that replace the code.
            is_setup = (
                caller.f_globals is vars(environment)
                and caller.f_locals.get("code") is python_frame.f_code
                and caller.f_locals.get("namespace") is namespace
            )
        if not isinstance(template, Template) and not is_setup:
            return None

        if _cvar._is_owned():
            if isinstance(template, Template):
                self._on_template_loaded(template, generation=0)
            return Source(python_frame.f_code.co_filename), None
        if not self._locations.active:
            return None
        if is_setup:
            return Source(python_frame.f_code.co_filename), None
        binding = self._on_template_loaded(template, generation=0)
        if binding is None:
            return Source(python_frame.f_code.co_filename), None
        return binding.source, binding.lines_by_code.get(
            python_frame.f_code, {}
        ).get(line)

    def on_breakpoint_hit(self, thread, python_frame, triggered_bps):
        """Called when a breakpoint hits in a template file.

        Creates a synthetic stack frame with template variable context
        and returns True if we handled it.
        """
        location = self.breakpoint_location(python_frame, python_frame.f_lineno)
        if location is None or location[1] is None:
            return False
        return self.on_step_hit(thread, python_frame, location)

    def on_step_hit(self, thread, python_frame, location):
        """Materialize fresh state at an already resolved executable anchor.

        Resolution must happen outside _cvar, not via its conservative locked
        fallback. Stepping does not manufacture breakpoint hits or hit counts.
        """
        source, line = location
        filename = source.path

        # Extract template variables from the Jinja2 generated code.
        # Jinja2 prefixes template variables with "l_<depth>_" (e.g. l_0_content).
        # Also try to get variables from the Jinja2 Context object.
        variables = {}
        local_vars = python_frame.f_locals

        # Extract from Jinja2 Context object first (most complete)
        context = local_vars.get("context")
        if context is not None:
            if hasattr(context, "parent") and isinstance(context.parent, dict):
                variables.update(context.parent)
            if hasattr(context, "vars"):
                variables.update(context.vars)

        # Override with actual local values (may be more current)
        import re
        for key, value in local_vars.items():
            m = re.match(r"l_\d+_(.*)", key)
            if m:
                var_name = m.group(1)
                variables[var_name] = value

        log.info(
            "Jinja2 template stop at {0}:{1}", filename, line
        )

        sf = SyntheticStackFrame(
            thread, source, line, "template", variables,
            template_location=TemplateLocation(python_frame, source, line),
        )
        thread.synthetic_frames.append(sf)
        return True
