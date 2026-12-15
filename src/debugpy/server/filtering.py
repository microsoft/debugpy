# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""File and module filtering for debugger exclusion rules.

This module provides functionality for determining whether a file or module
should be excluded from debugging based on user-configured rules.
"""

from __future__ import annotations

import fnmatch
import os
from collections import namedtuple
from functools import lru_cache
from pathlib import Path
from types import FrameType


ExcludeFilter = namedtuple("ExcludeFilter", ["name", "exclude", "is_path"])
"""
A filter rule for excluding files or modules from debugging.

Attributes:
    name: The glob pattern (for paths) or module name pattern
    exclude: True if matching files should be excluded, False if included
    is_path: True if this is a path filter, False if it's a module filter
"""


def _check_matches(patterns: list[str], paths: list[str]) -> bool:
    """Check if path components match pattern components.
    
    Supports glob patterns including ** for matching any number of path components.
    """
    if not patterns and not paths:
        # Matched to the end
        return True

    if (not patterns and paths) or (patterns and not paths):
        return False

    pattern = patterns[0].lower()
    path = paths[0].lower()

    if "*" not in pattern and "?" not in pattern:
        # No glob magic, exact match required
        if pattern != path:
            return False
    elif pattern == "**":
        if len(patterns) == 1:
            return True  # ** at end matches anything

        # ** can match zero or more path components
        for i in range(len(paths)):
            if _check_matches(patterns[1:], paths[i:]):
                return True
        return False
    elif not fnmatch.fnmatch(path, pattern):
        return False

    return _check_matches(patterns[1:], paths[1:])


def glob_matches_path(path: str, pattern: str) -> bool:
    """Check if a file path matches a glob pattern.
    
    Args:
        path: The file path to check
        pattern: The glob pattern to match against
        
    Returns:
        True if the path matches the pattern
    """
    sep = os.sep
    altsep = os.altsep
    
    if altsep:
        pattern = pattern.replace(altsep, sep)
        path = path.replace(altsep, sep)

    # Handle Windows drive letters
    drive = ""
    if len(path) > 1 and path[1] == ":":
        drive, path = path[0], path[2:]

    if drive and len(pattern) > 1:
        if pattern[1] == ":":
            if drive.lower() != pattern[0].lower():
                return False
            pattern = pattern[2:]

    patterns = pattern.split(sep)
    paths = path.split(sep)
    
    # Remove empty components from leading separator
    if paths and paths[0] == "":
        paths = paths[1:]
    if patterns and patterns[0] == "":
        patterns = patterns[1:]

    return _check_matches(patterns, paths)


def _resolve_glob_prefix(pattern: str) -> str:
    """Resolve an existing non-wildcard prefix of a path pattern."""
    sep = os.sep
    altsep = os.altsep
    normalized = pattern.replace(altsep, sep) if altsep else pattern
    parts = normalized.split(sep)
    wildcard_index = next(
        (i for i, part in enumerate(parts) if "*" in part or "?" in part),
        len(parts),
    )
    if wildcard_index == 0:
        return pattern
    prefix = sep.join(parts[:wildcard_index])
    if not prefix or not os.path.exists(prefix):
        return pattern
    # Avoid turning a bare root separator or drive into an unintended cwd path.
    if prefix in (sep, altsep) or (len(prefix) == 2 and prefix[1] == ":"):
        return pattern
    try:
        resolved_prefix = str(Path(prefix).resolve())
    except (OSError, RuntimeError):
        return pattern
    if wildcard_index == len(parts):
        return resolved_prefix
    tail = sep.join(parts[wildcard_index:])
    return resolved_prefix.rstrip("/\\") + sep + tail


@lru_cache(maxsize=4096)
def _exclude_by_rule_cached(
    filters: tuple[ExcludeFilter, ...],
    filename: str,
    module_name: str | None,
) -> bool | None:
    candidates: tuple[str, ...]
    if filename and not (filename.startswith("<") and filename.endswith(">")):
        try:
            resolved = str(Path(filename).resolve())
        except Exception:
            candidates = (filename,)
        else:
            candidates = (resolved, filename) if resolved != filename else (resolved,)
    else:
        candidates = (filename,)

    for filter in filters:
        if filter.is_path:
            if any(
                glob_matches_path(candidate, filter.name) for candidate in candidates
            ):
                return filter.exclude
        elif module_name is not None:
            if fnmatch.fnmatchcase(module_name, filter.name) or module_name.startswith(
                filter.name + "."
            ):
                return filter.exclude

    return None


class FilesFiltering:
    """Manages file filtering based on rules configuration."""

    def __init__(self):
        self._exclude_filters: tuple[ExcludeFilter, ...] = ()
        self._has_module_filters = False

    @property
    def has_filters(self) -> bool:
        return bool(self._exclude_filters)

    @property
    def has_module_filters(self) -> bool:
        return self._has_module_filters

    def set_exclude_filters(self, rules: list[dict]) -> list[str]:
        """Set exclude filters from rules configuration.

        Args:
            rules: List of rule dicts with "path" or "module" and "include" keys

        Returns:
            List of error messages for invalid rules
        """
        errors = []
        self._exclude_filters = ()
        self._has_module_filters = False
        _exclude_by_rule_cached.cache_clear()

        if not isinstance(rules, list):
            self._exclude_filters = ()
            errors.append(f'Invalid "rules" (expected list of dicts). Found: {rules}')
            return errors

        directory_exclude_filters = []
        module_exclude_filters = []
        glob_exclude_filters = []

        for rule in rules:
            if not isinstance(rule, dict):
                errors.append(f'Invalid "rule" (expected dict). Found: {rule}')
                continue

            include = rule.get("include")
            if include is None:
                errors.append(
                    f'Invalid "rule" (expected dict with "include"). Found: {rule}'
                )
                continue

            path = rule.get("path")
            module = rule.get("module")

            if path is None and module is None:
                errors.append(
                    f'Invalid "rule" (expected dict with "path" or "module"). Found: {rule}'
                )
                continue

            if path is not None:
                if not isinstance(path, str):
                    errors.append(
                        f'Invalid "rule" (expected "path" to be a string). Found: {rule}'
                    )
                    continue
                glob_pattern = _resolve_glob_prefix(path)
                if "*" not in path and "?" not in path:
                    # It's a directory or exact file path
                    if os.path.isdir(glob_pattern):
                        # Add /** to match files under directory
                        if not glob_pattern.endswith("/") and not glob_pattern.endswith(
                            "\\"
                        ):
                            glob_pattern += "/"
                        glob_pattern += "**"
                    directory_exclude_filters.append(
                        ExcludeFilter(glob_pattern, not include, True)
                    )
                else:
                    glob_exclude_filters.append(
                        ExcludeFilter(glob_pattern, not include, True)
                    )
            elif module is not None:
                if not isinstance(module, str):
                    errors.append(
                        f'Invalid "rule" (expected "module" to be a string). Found: {rule}'
                    )
                    continue
                module_exclude_filters.append(ExcludeFilter(module, not include, False))

        # Sort directory filters so longer paths match first
        directory_exclude_filters = sorted(
            directory_exclude_filters,
            key=lambda f: -len(f.name),
        )
        module_exclude_filters = sorted(
            module_exclude_filters,
            key=lambda f: -len(f.name),
        )

        self._has_module_filters = bool(module_exclude_filters)
        self._exclude_filters = tuple(
            directory_exclude_filters + glob_exclude_filters + module_exclude_filters
        )

        return errors

    def exclude_by_rule(
        self, filename: str, module_name: str | None = None
    ) -> bool | None:
        """Evaluate configured rules for a file/module.

        Args:
            filename: The path of the file to check
            module_name: The frame's module name, when available

        Returns:
            True if a rule explicitly excludes the file/module, False if a rule
            explicitly includes it, or None if no rule matched.
        """
        filters = self._exclude_filters
        if not filters:
            return None

        if (
            filename
            and not os.path.isabs(filename)
            and not (filename.startswith("<") and filename.endswith(">"))
        ):
            try:
                filename = os.path.join(os.getcwd(), filename)
            except OSError:
                pass

        module_key = module_name if isinstance(module_name, str) else None
        return _exclude_by_rule_cached(filters, filename, module_key)

    def frame_exclude_by_rule(self, frame: FrameType | None) -> bool | None:
        """Evaluate configured rules for a frame.

        Returns:
            True if explicitly excluded, False if explicitly included, or None
            if no rule matched.
        """
        if frame is None or not self._exclude_filters:
            return None
        return self.exclude_by_rule(
            frame.f_code.co_filename, frame.f_globals.get("__name__")
        )

    def is_excluded(self, filename: str, module_name: str | None = None) -> bool:
        """Check if a file should be excluded based on rules.

        Args:
            filename: The absolute path of the file to check
            module_name: The frame's module name, when available

        Returns:
            True if the file should be excluded (not debugged)
        """
        return self.exclude_by_rule(filename, module_name) is True

    def is_frame_excluded(self, frame: FrameType | None) -> bool:
        """Check if a frame should be excluded based on rules.

        Args:
            frame: The frame to check

        Returns:
            True if the frame should be excluded
        """
        return self.frame_exclude_by_rule(frame) is True
    
    def find_first_non_excluded_frame(self, frame: FrameType) -> FrameType | None:
        """Walk up the frame stack to find the first non-excluded frame.
        
        Args:
            frame: The frame to start from
            
        Returns:
            The first non-excluded frame, or None if all are excluded
        """
        while frame is not None:
            if not self.is_frame_excluded(frame):
                return frame
            frame = frame.f_back
        return None


# Global instance used by the tracer
_files_filtering = FilesFiltering()


def get_files_filtering() -> FilesFiltering:
    """Get the global files filtering instance."""
    return _files_filtering
