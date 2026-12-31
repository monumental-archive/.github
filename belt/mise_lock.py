"""Write a tree's mise locks, each platform solved for one fixed machine (#3932).

`mise lock` solves a `conda:` tool for a described machine: its macOS or
glibc, its kernel, its processor, its GPU. For the platform mise runs on it
reads the machine itself, so the same pins gave another lock on another
host. mise reads the `CONDA_OVERRIDE_*` variables in place of the machine,
so each platform is solved here under the ones MACHINES gives it, on every
host. An `[env]` entry of a mise config does not reach that solver.

This is the one place the belt writes a lock with mise. `belt lock-follow`,
`belt canon-bump` and `audit:lock-idempotent` each hand `write` the means to
start mise where and as they need it.

The processor's variable holds one value for a whole run and the platforms
differ in it, so each platform is a run of its own.
"""

from typing import TYPE_CHECKING

from belt.lock_platforms import lock_entries, readable

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from pathlib import Path

# What every variable the solver reads its machine from starts with.
OVERRIDE = "CONDA_OVERRIDE_"
# Every platform's: the solver reads an empty value as no GPU.
NO_GPU = {
    "CONDA_OVERRIDE_CUDA": "",
    "CONDA_OVERRIDE_CUDA_ARCH": "",
    "CONDA_OVERRIDE_AMDGPU": "",
    "CONDA_OVERRIDE_AMDGPU_ARCH": "",
}
# The machine each platform is solved for, by mise's key: the defaults of the
# solver's own library (rattler_virtual_packages 8.1.8), which mise takes for
# every platform it is not running on. A value is raised here when a pinned
# version has no build for the machine; mise refuses that lock by name. A
# platform that is not here has no conda packages.
MACHINES = {
    "linux-x64": {
        "CONDA_OVERRIDE_GLIBC": "2.28",
        "CONDA_OVERRIDE_LINUX": "4.18",
        "CONDA_OVERRIDE_ARCHSPEC": "x86_64",
    },
    "linux-arm64": {
        "CONDA_OVERRIDE_GLIBC": "2.28",
        "CONDA_OVERRIDE_LINUX": "4.18",
        "CONDA_OVERRIDE_ARCHSPEC": "aarch64",
    },
    "macos-x64": {
        "CONDA_OVERRIDE_OSX": "13.0",
        "CONDA_OVERRIDE_ARCHSPEC": "x86_64",
    },
    "macos-arm64": {
        "CONDA_OVERRIDE_OSX": "13.0",
        "CONDA_OVERRIDE_ARCHSPEC": "m1",
    },
    "windows-x64": {
        "CONDA_OVERRIDE_WIN": "10.0",
        "CONDA_OVERRIDE_ARCHSPEC": "x86_64",
    },
}


def platforms(locks: Iterable[Path]) -> list[str]:
    """Name the platforms the locks hold a tool for.

    A lock that is not there names none. One that cannot be read is
    `readable`'s refusal.

    Returns:
        Each platform's key once, sorted.

    """
    return sorted({
        key
        for lock in locks
        if lock.exists()
        for _, _, keys in readable(lock, lock_entries)
        for key in keys
    })


def restore(locks: list[Path], before: Mapping[Path, bytes]) -> None:
    """Put each lock back to the bytes it had, or take away one that was not there."""
    for lock in locks:
        if lock in before:
            lock.write_bytes(before[lock])
        else:
            lock.unlink(missing_ok=True)


def write(
    named: list[str],
    locks: list[Path],
    env: Mapping[str, str],
    start: Callable[[list[str], dict[str, str]], None],
) -> None:
    """Have mise write the locks, one run for each platform.

    `named` are the platforms the locks held before the first run. Where
    they held none, one run writes them for the platforms mise chooses. It
    solves this machine's own for this machine, so it only says which they
    are: the locks are put back as they were before each platform's run. A
    lock that names no platform still, since no tool in it has a download
    of its own, holds nothing solved for a machine, and is kept.

    `start` runs a command in an environment, and raises where it fails. The
    environment is `env`, with no variable of the solver's but the
    platform's own.
    """
    base = {k: v for k, v in env.items() if not k.startswith(OVERRIDE)} | NO_GPU
    if not named:
        before = {lock: lock.read_bytes() for lock in locks if lock.exists()}
        start(["mise", "lock"], base)
        named = platforms(locks)
        if named:
            restore(locks, before)
    for key in named:
        start(["mise", "lock", "--platform", key], base | MACHINES.get(key, {}))
