"""Write a tree's mise locks, solved for one fixed machine on any host (#3932).

mise solves a `conda:` tool for a described machine: its macOS or glibc, its
kernel, its processor, its GPU. For the platform it runs on it reads the
machine itself, so the same pins gave another lock on another host. For every
other platform it takes its solver's own defaults. The solver reads the
`CONDA_OVERRIDE_*` variables in place of the machine, and an `[env]` entry of
a mise config does not reach it, so they are set here, where the belt starts
`mise lock`, and nowhere else does it start one.
"""

import sys
from typing import TYPE_CHECKING

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

# What every variable the solver reads its machine from starts with.
OVERRIDE = "CONDA_OVERRIDE_"
# On every host, no processor of its own and no GPU: the solver reads an empty
# value as none. One value holds for the whole run, and x64 and arm64 differ in
# their processor.
NONE = {
    "CONDA_OVERRIDE_ARCHSPEC": "",
    "CONDA_OVERRIDE_CUDA": "",
    "CONDA_OVERRIDE_CUDA_ARCH": "",
    "CONDA_OVERRIDE_AMDGPU": "",
    "CONDA_OVERRIDE_AMDGPU_ARCH": "",
}
# The host's own system, by `sys.platform`, at the defaults of the solver's
# library (rattler_virtual_packages 8.1.8), which a host of the other system
# solves it for. The host's row alone is set, since on the host's own platform
# the solver applies every one it is given, another system's among them. A
# value is raised here when a pinned version has no build for the machine; mise
# refuses that lock by name.
SYSTEMS = {
    "linux": {"CONDA_OVERRIDE_GLIBC": "2.28", "CONDA_OVERRIDE_LINUX": "4.18"},
    "darwin": {"CONDA_OVERRIDE_OSX": "13.0"},
}


def write[T](
    env: Mapping[str, str], start: Callable[[list[str], dict[str, str]], T]
) -> T:
    """Have mise write the locks of the tree `start` runs it in.

    `start` runs a command in an environment: `env`, with the fixed machine's
    variables in place of any `env` had.

    Returns:
        What `start` does.

    Raises:
        findings.RefusedError: the host is neither Linux nor macOS.

    """
    system = SYSTEMS.get(sys.platform)
    if system is None:
        raise findings.RefusedError(
            f"`mise lock` is started on Linux or macOS, and this is {sys.platform}",
            ["a lock written here would be solved for this machine"],
        )
    kept = {name: v for name, v in env.items() if not name.startswith(OVERRIDE)}
    return start(["mise", "lock"], kept | NONE | system)
