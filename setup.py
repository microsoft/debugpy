#!/usr/bin/env python

# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import os
import os.path
from pathlib import Path
import setuptools
import sys
import sysconfig


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import versioneer  # noqa

del sys.path[0]


def get_buildplatform():
    if "-p" in sys.argv:
        return sys.argv[sys.argv.index("-p") + 1]
    return None


def tracing_extensions():
    if sys.implementation.name != "cpython":
        return []
    free_threaded = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
    names = ["_interrupt"]
    if (
        free_threaded
        and sys.version_info[:2] in {(3, 14), (3, 15)}
        and sys.platform in {"win32", "linux", "darwin"}
    ):
        names.append("_live_code")
    windows = sys.platform == "win32"
    return [
        setuptools.Extension(
            f"debugpy.server.tracing.{name}",
            [f"src/debugpy/server/tracing/{name}.c"],
            define_macros=[("Py_GIL_DISABLED", "1")]
            if windows and free_threaded
            else [],
            extra_compile_args=(
                ["/guard:cf"]
                if windows
                else ["-fstack-protector-strong", "-D_FORTIFY_SOURCE=2"]
            ),
            extra_link_args=["/guard:cf", "/DYNAMICBASE", "/NXCOMPAT"]
            if windows
            else [],
        )
        for name in names
    ]


def wheel_attach_binaries(plat_name):
    if plat_name.startswith("macosx-"):
        arch = plat_name.rsplit("-", 1)[-1]
        return {
            "arm64": ("attach_arm64.dylib",),
            "x86_64": ("attach_x86_64.dylib",),
            "universal2": ("attach_arm64.dylib", "attach_x86_64.dylib"),
        }.get(arch, ())
    return {
        "linux-x86_64": ("attach_linux_amd64.so",),
        "linux-aarch64": ("attach_linux_aarch64.so",),
        "linux-armv7l": ("attach_linux_arm.so",),
        "linux-i686": ("attach_linux_x86.so",),
        "win32": ("attach_x86.dll",),
        # A 64-bit Windows injector also selects the x86 DLL for 32-bit targets.
        "win-amd64": ("attach_amd64.dll", "attach_x86.dll"),
        "win-arm64": ("attach_arm64.dll", "attach_x86.dll"),
    }.get(plat_name, ())


with open("DESCRIPTION.md", "r") as fh:
    long_description = fh.read()


if __name__ == "__main__":
    portable = os.environ.get("DEBUGPY_BUILD_PORTABLE") == "1"
    extras = {}
    platforms = get_buildplatform()
    if platforms is not None:
        extras["platforms"] = platforms

    cmds = versioneer.get_cmdclass()

    class BuildPy(cmds["build_py"]):
        def build_package_data(self):
            super().build_package_data()
            if self.dry_run or (not portable and not self.distribution.ext_modules):
                return
            # Filter only the staged build, not the complete sdist or source tree.
            plat_name = self.get_finalized_command("build").plat_name
            keep = () if portable else wheel_attach_binaries(plat_name)
            directory = Path(
                self.build_lib, "debugpy", "server", "injection", "binaries"
            )
            for binary in directory.glob("*"):
                if (
                    binary.suffix in {".dll", ".so", ".dylib"}
                    and binary.name not in keep
                ):
                    binary.unlink()

    cmds["build_py"] = BuildPy

    setuptools.setup(
        name="debugpy",
        version=versioneer.get_version(),
        description="An implementation of the Debug Adapter Protocol for Python",  # noqa
        long_description=long_description,
        long_description_content_type="text/markdown",
        license="MIT",
        author="Microsoft Corporation",
        author_email="ptvshelp@microsoft.com",
        url="https://aka.ms/debugpy",
        project_urls={
            "Source": "https://github.com/microsoft/debugpy",
        },
        python_requires=">=3.10",
        classifiers=[
            "Development Status :: 5 - Production/Stable",
            "Programming Language :: Python :: 3.10",
            "Programming Language :: Python :: 3.11",
            "Programming Language :: Python :: 3.12",
            "Programming Language :: Python :: 3.13",
            "Programming Language :: Python :: 3.14",
            "Programming Language :: Python :: 3.15",
            "Topic :: Software Development :: Debuggers",
            "Operating System :: Microsoft :: Windows",
            "Operating System :: MacOS",
            "Operating System :: POSIX",
            "License :: OSI Approved :: MIT License",
        ],
        package_dir={"": "src"},
        packages=setuptools.find_packages(where="src"),
        ext_modules=[] if portable else tracing_extensions(),
        package_data={
            "debugpy": ["ThirdPartyNotices.txt", "py.typed"],
            "debugpy.server": ["_subprocess_bootstrap/sitecustomize.py"],
            "debugpy.server.tracing": ["*.pyi"],
            "debugpy.server.injection": [
                "binaries/*.so",
                "binaries/*.dylib",
                "binaries/*.dll",
                "helpers/*.py",
                "posix/*.c",
                "posix/*.sh",
                "windows/*.c",
                "windows/*.bat",
            ],
        },
        cmdclass=cmds,
        # Allow invoking the CLI and adapter directly, instead of via
        # "python -m debugpy" / "python -m debugpy.adapter".
        entry_points={
            "console_scripts": [
                "debugpy = debugpy.server.cli:main",
                "debugpy-adapter = debugpy.adapter.__main__:main",
            ],
        },
        **extras,
    )
