"""Tests for the store of stand-in programs, tests/support/standins.py (#3250).

Each row plants from the session's own store, as every other row does.
"""

import stat
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import findings, pinned
from tests.support import standins

if TYPE_CHECKING:
    from pathlib import Path


HELLO = "#!/bin/sh\necho hello\n"
GOODBYE = "#!/bin/sh\necho goodbye\n"
# One row's alone, so every link to it is that row's.
TWICE = "#!/bin/sh\necho twice\n"


def said(program: Path) -> str:
    """Run a program.

    Returns:
        What it printed.

    """
    return subprocess.run([program], capture_output=True, text=True, check=True).stdout


def test_a_text_asked_for_twice_is_written_once_and_linked_twice(
    store: standins.Store, tmp_path: Path
) -> None:
    """Both paths are one file, whose third name is the store's."""
    first = store.plant(tmp_path / "one" / "cargo", TWICE)
    second = store.plant(tmp_path / "two" / "go", TWICE)
    assert first.samefile(second)
    assert first.stat().st_nlink == 3


def test_two_texts_are_two_programs(store: standins.Store, tmp_path: Path) -> None:
    """Each path runs its own text."""
    hello = store.plant(tmp_path / "hello", HELLO)
    goodbye = store.plant(tmp_path / "goodbye", GOODBYE)
    assert not hello.samefile(goodbye)
    assert (said(hello), said(goodbye)) == ("hello\n", "goodbye\n")


def test_a_linked_program_runs_and_is_a_regular_file_at_the_path_asked_for(
    store: standins.Store, tmp_path: Path
) -> None:
    """In a directory made for it, resolving to itself and never to the store."""
    path = tmp_path / "made" / "bin" / "cargo"
    assert store.plant(path, HELLO) == path
    assert said(path) == "hello\n"
    assert stat.S_ISREG(path.lstat().st_mode)
    assert path.resolve() == tmp_path.resolve() / "made" / "bin" / "cargo"


def test_planting_again_replaces_the_program_at_that_path_alone(
    store: standins.Store, tmp_path: Path
) -> None:
    """The other path that has the first text keeps it."""
    kept = store.plant(tmp_path / "kept", HELLO)
    replaced = store.plant(tmp_path / "replaced", HELLO)
    store.plant(replaced, GOODBYE)
    assert (said(kept), said(replaced)) == ("hello\n", "goodbye\n")


def test_a_planted_program_refuses_a_write(
    store: standins.Store, tmp_path: Path
) -> None:
    """A row cannot change the program every other row runs."""
    path = store.plant(tmp_path / "cargo", HELLO)
    with pytest.raises(PermissionError):
        path.write_text(GOODBYE)
    assert said(path) == "hello\n"


def test_a_real_tool_is_installed_once_and_runs_from_the_path_asked_for(
    store: standins.Store, tmp_path: Path
) -> None:
    """A copy, never the tool itself, shared by every row that asks."""
    tool = tmp_path / "real" / "tool"
    tool.parent.mkdir()
    tool.write_text(HELLO)
    tool.chmod(0o755)
    first = store.install(tmp_path / "one" / "gh", str(tool))
    second = store.install(tmp_path / "two" / "gh", str(tool))
    assert first.samefile(second)
    assert not first.samefile(tool)
    assert (first.resolve().parent, said(first)) == (
        (tmp_path / "one").resolve(),
        "hello\n",
    )


def test_a_toolchain_is_named_by_the_mise_beside_it(
    store: standins.Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The planted command, by its path; one that is not planted, refused."""
    cargo = store.toolchain(tmp_path / "bin" / "cargo", HELLO)
    monkeypatch.setenv("PATH", str(cargo.parent))
    assert pinned.toolchain("cargo") == str(cargo)
    with pytest.raises(findings.RefusedError) as refused:
        pinned.toolchain("org-no-such-tool")
    assert str(refused.value) == standins.unpinned("org-no-such-tool")


def test_a_rows_own_mise_stays(store: standins.Store, tmp_path: Path) -> None:
    """A mise planted first is not replaced by the one that only names."""
    mise = store.plant(tmp_path / "mise", GOODBYE)
    store.toolchain(tmp_path / "cargo", HELLO)
    assert said(mise) == "goodbye\n"
