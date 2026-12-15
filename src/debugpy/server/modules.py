# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Session-local module identities shared by DAP inspection requests and events."""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from types import FrameType, FunctionType
from weakref import ReferenceType, ref

from debugpy.common import log


# Obtain the wrapper type without importing private functools implementation names.
_CACHE_WRAPPER_TYPE = type(lru_cache()(lambda: None))


class ModuleRegistry:
    """Keep module identities stable without retaining unloaded module objects."""

    def __init__(self):
        self._identities: dict[str, tuple[ReferenceType[object], int]] = {}
        self._modules: dict[int, dict] = {}
        self._next_id = 1

    @staticmethod
    def _is_main_alias(name, module):
        return name == "__mp_main__" and module is sys.modules.get("__main__")

    @staticmethod
    def _owns_spawned_globals(module_globals: dict, frame_globals: dict) -> bool:
        # spawn copies runpy's namespace, but exported functions keep the original
        # globals. Require one of those functions, not just a matching module path.
        pending = list(module_globals.values())
        seen = {}
        while pending:
            value = pending.pop()
            if id(value) in seen:
                continue
            # Retain visited objects during traversal so their ids cannot be reused.
            seen[id(value)] = value
            value_type = type(value)
            if value_type is FunctionType or value_type is _CACHE_WRAPPER_TYPE:
                if value_type is FunctionType and value.__globals__ is frame_globals:
                    return True
                # Only exact built-in types: no arbitrary __wrapped__ descriptors
                # or overridden dictionary methods may run during stack inspection.
                for name, wrapped in list(dict.items(value.__dict__)):
                    if type(name) is str and name == "__wrapped__":
                        pending.append(wrapped)
                        break
            elif issubclass(value_type, type):
                # Bypass metaclass hooks while inspecting methods and nested classes.
                attributes = type.__dict__["__dict__"].__get__(value)
                name = attributes.get("__module__")
                if type(name) is str and name == "__mp_main__":
                    pending.extend(attributes.values())
            elif value_type is staticmethod or value_type is classmethod:
                pending.append(value.__func__)
            elif value_type is property:
                pending.extend((value.fget, value.fset, value.fdel))
        return False

    def _describe(self, name: str, module: object) -> dict | None:
        previous = self._identities.get(name)
        if previous is not None and previous[0]() is module:
            module_id = previous[1]
        else:
            try:
                module_ref = ref(module)
            except TypeError:
                # Strong references would retain unloaded objects; id() can be reused.
                log.debug(
                    "Skipping module {0!r}: its object does not support weak references",
                    name,
                )
                return None
            module_id = self._next_id
            self._next_id += 1
            self._identities[name] = (module_ref, module_id)

        attributes = vars(module)
        result = {"id": module_id, "name": name}
        path = attributes.get("__file__")
        if path is not None:
            try:
                result["path"] = os.fsdecode(os.path.abspath(path))
            except (OSError, ValueError, TypeError):
                pass  # Some modules have no usable filesystem path.
        version = attributes.get("__version__")
        # Identity checks also avoid custom metaclass comparison hooks.
        if any(type(version) is scalar for scalar in (str, int, float, bool)):
            if version:
                try:
                    result["version"] = str(version)
                except ValueError:
                    log.debug("Skipping unrepresentable version for module {0!r}", name)
        elif version is not None:
            log.debug("Skipping non-scalar version for module {0!r}", name)
        self._modules[module_id] = result
        return result

    def loaded_modules(self) -> list[dict]:
        result = []
        for name, module in list(sys.modules.items()):
            if module is None or self._is_main_alias(name, module):
                continue
            description = self._describe(name, module)
            if description is not None:
                result.append(description)
        return result

    def for_frame(self, frame: FrameType) -> dict | None:
        """Resolve globals owned directly or through a spawned main's functions."""
        name = frame.f_globals.get("__name__")
        if not isinstance(name, str):
            return None
        module = sys.modules.get(name)
        if module is None:
            return None
        module_globals = getattr(module, "__dict__", None)
        if module_globals is not frame.f_globals:
            if (
                not self._is_main_alias(name, module)
                or type(module_globals) is not dict
                or not self._owns_spawned_globals(module_globals, frame.f_globals)
            ):
                return None
        if self._is_main_alias(name, module):
            name = "__main__"
        return self._describe(name, module)

    def get(self, module_id: int) -> dict:
        return self._modules[module_id]
