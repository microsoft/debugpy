# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Dependency-free runtime compatibility of the shared override decorator."""

from pathlib import Path
import subprocess
import sys
from textwrap import dedent


_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_override_import_without_site_packages():
    code = dedent(
        f"""
        import sys
        sys.path.insert(0, {str(_REPO_ROOT / "src")!r})
        from debugpy.common.typing import override

        def member(value):
            return value + 1

        assert override(member) is member
        assert member(3) == 4
        assert "typing_extensions" not in sys.modules
        assert "debugpy.server" not in sys.modules
        """
    )
    result = subprocess.run(
        [sys.executable, "-S", "-c", code],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
