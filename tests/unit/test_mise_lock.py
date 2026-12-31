"""belt/mise_lock.py: which runs write a tree's locks, and under what (#3932).

Each row hands `write` a starter that records the command and the
variables of the solver it was given, and writes a lock where mise would.
"""

from typing import TYPE_CHECKING

import pytest

from belt import findings, mise_lock

if TYPE_CHECKING:
    from pathlib import Path

NO_GPU = {
    "CONDA_OVERRIDE_CUDA": "",
    "CONDA_OVERRIDE_CUDA_ARCH": "",
    "CONDA_OVERRIDE_AMDGPU": "",
    "CONDA_OVERRIDE_AMDGPU_ARCH": "",
}
GLIBC = {"CONDA_OVERRIDE_GLIBC": "2.28", "CONDA_OVERRIDE_LINUX": "4.18"}
OSX = {"CONDA_OVERRIDE_OSX": "13.0"}
WIN = {"CONDA_OVERRIDE_WIN": "10.0"}
# Issue #3932's table, stated again: a value moves here and there together.
MACHINES = {
    "linux-arm64": GLIBC | {"CONDA_OVERRIDE_ARCHSPEC": "aarch64"},
    "linux-x64": GLIBC | {"CONDA_OVERRIDE_ARCHSPEC": "x86_64"},
    "macos-arm64": OSX | {"CONDA_OVERRIDE_ARCHSPEC": "m1"},
    "macos-x64": OSX | {"CONDA_OVERRIDE_ARCHSPEC": "x86_64"},
    "windows-x64": WIN | {"CONDA_OVERRIDE_ARCHSPEC": "x86_64"},
}
# What this machine might say of itself, a variable of no platform's included.
HOST = {
    "PATH": "/bin",
    "CONDA_OVERRIDE_OSX": "26.0",
    "CONDA_OVERRIDE_GLIBC": "2.43",
    "CONDA_OVERRIDE_ARCHSPEC": "zen4",
    "CONDA_OVERRIDE_CUDA": "12.9",
    "CONDA_OVERRIDE_NEW": "1",
}

type Run = tuple[list[str], dict[str, str]]


def locked(tool: str, *platforms: str) -> str:
    """Write a lock that holds one tool for some platforms.

    Returns:
        The lock's text.

    """
    tables = [f'[tools.{tool}."platforms.{key}"]\n' for key in platforms]
    return f'[[tools.{tool}]]\nversion = "1"\n{"".join(tables)}'


def run(key: str) -> Run:
    """Spell the one run that locks a platform.

    Returns:
        Its command, and the whole environment it has under HOST.

    """
    machine = {"PATH": "/bin"} | NO_GPU | MACHINES.get(key, {})
    return ["mise", "lock", "--platform", key], machine


def test_each_platform_is_locked_for_its_own_fixed_machine(tmp_path: Path) -> None:
    """One run each, under its row and no GPU, whatever the host's own say."""
    locks = [tmp_path / "mise.lock", tmp_path / "mise.go.lock", tmp_path / "gone.lock"]
    locks[0].write_text(locked("rg", "macos-arm64", "linux-x64"))
    locks[1].write_text(locked("go", "linux-arm64", "linux-x64"))
    runs: list[Run] = []
    named = mise_lock.platforms(locks)
    mise_lock.write(named, locks, HOST, lambda *started: runs.append(started))
    assert runs == [run("linux-arm64"), run("linux-x64"), run("macos-arm64")]


@pytest.mark.parametrize("key", [*MACHINES, "linux-x64-musl"])
def test_a_platforms_run_holds_its_row_alone(key: str) -> None:
    """Every row of the table; a platform with no conda packages has no GPU alone."""
    runs: list[Run] = []
    mise_lock.write([key], [], HOST, lambda *started: runs.append(started))
    assert runs == [run(key)]


def test_a_tree_never_locked_is_locked_once_then_for_each_platform(
    tmp_path: Path,
) -> None:
    """The first run is for the platforms mise chooses, and names no machine."""
    lock = tmp_path / "mise.lock"
    runs: list[Run] = []

    def start(command: list[str], env: dict[str, str]) -> None:
        runs.append((command, env))
        lock.write_text(locked("rg", "windows-x64", "linux-x64"))

    mise_lock.write(mise_lock.platforms([lock]), [lock], HOST, start)
    first = (["mise", "lock"], {"PATH": "/bin"} | NO_GPU)
    assert runs == [first, run("linux-x64"), run("windows-x64")]


def test_a_lock_that_cannot_be_read_is_refused_by_name(tmp_path: Path) -> None:
    """Never read as one that names no platform."""
    lock = tmp_path / "mise.lock"
    lock.write_text("tools = 1\n")
    with pytest.raises(findings.RefusedError) as refused:
        mise_lock.platforms([lock])
    assert refused.value.subject == str(lock)
    assert str(refused.value) == "cannot be read — tools is not an object"
