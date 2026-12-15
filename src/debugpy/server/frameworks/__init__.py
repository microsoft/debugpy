# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Framework-specific debugging support (Django, Jinja2, etc.)."""

from debugpy.common import log

_active_framework = None


def activate(config: dict, adapter):
    """Activate framework-specific debugging based on session config."""
    global _active_framework

    if _active_framework is not None:
        deactivate(_active_framework._adapter)

    if config.get("django"):
        from debugpy.server.frameworks.django import DjangoFramework

        _active_framework = DjangoFramework(adapter)
        _active_framework.activate()
        log.info("Django framework debugging activated.")

    elif config.get("jinja"):
        from debugpy.server.frameworks.jinja2 import Jinja2Framework

        _active_framework = Jinja2Framework(adapter)
        _active_framework.activate()
        log.info("Jinja2 framework debugging activated.")


def get_active_framework():
    """Return the currently active framework, or None."""
    return _active_framework


def deactivate(adapter):
    """Retire framework hooks owned by a departing session."""
    global _active_framework
    if _active_framework is not None and _active_framework._adapter is adapter:
        if hasattr(_active_framework, "deactivate"):
            _active_framework.deactivate()
        _active_framework = None


def reset_for_fork(adapter):
    """Retire inherited caches and hooks before the fork child reconnects."""
    framework = _active_framework
    template_sources = getattr(adapter, "_template_sources", None)
    if framework is not None and framework._template_sources is not template_sources:
        framework._template_sources.reset_for_fork()
    if template_sources is not None:
        template_sources.reset_for_fork()
    locations = adapter._template_locations if adapter is not None else None
    caches = [locations] if locations is not None else []
    if framework is not None and framework._locations is not locations:
        caches.append(framework._locations)
    for cache in caches:
        cache.reset_for_fork()
    for cache in caches:
        cache.close()
    if framework is not None:
        deactivate(framework._adapter)


def on_exception(exc, thread, python_frame, traceback) -> bool:
    """Let the active framework handle an exception.

    Returns True if the framework created a synthetic frame for it.
    """
    framework = _active_framework
    if framework is not None:
        return framework.on_exception(exc, thread, python_frame, traceback)
    return False


def on_breakpoint_hit(thread, python_frame, triggered_bps) -> bool:
    """Let the active framework handle a breakpoint hit.

    The framework may add synthetic frames (e.g., with name="template"
    for template breakpoints).  Returns True if the framework handled it.
    """
    framework = _active_framework
    if framework is not None and hasattr(framework, "on_breakpoint_hit"):
        return framework.on_breakpoint_hit(thread, python_frame, triggered_bps)
    return False


def breakpoint_location(python_frame, line):
    """Resolve template bindings outside _cvar; observation may send DAP events.

    None leaves ordinary Python matching unchanged. A returned source with a
    None line denotes generated code with no executable template binding.
    """
    framework = _active_framework
    if framework is not None and hasattr(framework, "breakpoint_location"):
        return framework.breakpoint_location(python_frame, line)
    return None


def on_step_hit(thread, python_frame, location):
    """Materialize a step using the binding resolved before acquiring _cvar."""
    framework = _active_framework
    if framework is not None and hasattr(framework, "on_step_hit"):
        return framework.on_step_hit(thread, python_frame, location)
    return False


def source_for_code(code):
    """Return a framework-provided original source for a synthetic code object."""
    framework = _active_framework
    if framework is not None:
        return framework._template_sources.source_for_code(code)
    return None
