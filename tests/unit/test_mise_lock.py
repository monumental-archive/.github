"""belt/mise_lock.py: the one run that writes a tree's locks (#3932)."""

import sys

import pytest

from belt import findings, mise_lock

# Issue #3932's table, stated again: a value moves here and there together.
NONE = {
    "CONDA_OVERRIDE_ARCHSPEC": "",
    "CONDA_OVERRIDE_CUDA": "",
    "CONDA_OVERRIDE_CUDA_ARCH": "",
    "CONDA_OVERRIDE_AMDGPU": "",
    "CONDA_OVERRIDE_AMDGPU_ARCH": "",
}
# What a caller's environment might say, a variable of no row's included.
CALLER = {
    "PATH": "/bin",
    "CONDA_OVERRIDE_OSX": "26.0",
    "CONDA_OVERRIDE_GLIBC": "2.43",
    "CONDA_OVERRIDE_WIN": "11.0",
    "CONDA_OVERRIDE_ARCHSPEC": "zen4",
    "CONDA_OVERRIDE_CUDA": "12.9",
    "CONDA_OVERRIDE_NEW": "1",
}


@pytest.mark.parametrize(
    ("host", "system"),
    [
        ("linux", {"CONDA_OVERRIDE_GLIBC": "2.28", "CONDA_OVERRIDE_LINUX": "4.18"}),
        ("darwin", {"CONDA_OVERRIDE_OSX": "13.0"}),
    ],
)
def test_the_locks_are_solved_for_the_fixed_machine(
    host: str, system: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One plain run, under the host system's row alone, whatever the caller's say."""
    monkeypatch.setattr(sys, "platform", host)
    started = mise_lock.write(CALLER, lambda command, env: (command, env))
    assert started == (["mise", "lock"], {"PATH": "/bin"} | NONE | system)


def test_a_host_of_no_row_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """By its name, and mise is not started."""
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(findings.RefusedError) as refused:
        mise_lock.write(CALLER, lambda *_: pytest.fail("started"))
    assert (str(refused.value), refused.value.detail) == (
        "`mise lock` is started on Linux or macOS, and this is win32",
        ("a lock written here would be solved for this machine",),
    )
