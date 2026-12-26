"""Tests for the store of stand-in programs, tests/support/standins.py (#3250).

Each row has a store of its own, so what it counts is what it planted.
"""

import stat
import subprocess
from typing import TYPE_CHECKING

import pytest

from tests.support import standins

if TYPE_CHECKING:
    from pathlib import Path

HELLO = "#!/bin/sh\necho hello\n"
GOODBYE = "#!/bin/sh\necho goodbye\n"


@pytest.fixture
def own(tmp_path: Path) -> standins.Store:
    """Give each row an empty store.

    Returns:
        The row's store.

    """
    folder = tmp_path / "store"
    folder.mkdir()
    return standins.Store(folder)


def said(program: Path) -> str:
    """Run a program.

    Returns:
        What it printed.

    """
    return subprocess.run([program], capture_output=True, text=True, check=True).stdout


def test_a_text_asked_for_twice_is_written_once_and_linked_twice(
    own: standins.Store, tmp_path: Path
) -> None:
    """One file in the store, and both paths are it."""
    first = own.plant(tmp_path / "one" / "cargo", HELLO)
    second = own.plant(tmp_path / "two" / "go", HELLO)
    [program] = own.folder.iterdir()
    assert program.samefile(first)
    assert program.samefile(second)
    assert program.stat().st_nlink == 3


def test_two_texts_are_two_programs(own: standins.Store, tmp_path: Path) -> None:
    """Each path runs its own text."""
    hello = own.plant(tmp_path / "hello", HELLO)
    goodbye = own.plant(tmp_path / "goodbye", GOODBYE)
    assert len(list(own.folder.iterdir())) == 2
    assert (said(hello), said(goodbye)) == ("hello\n", "goodbye\n")


def test_a_linked_program_runs_and_is_a_regular_file_at_the_path_asked_for(
    own: standins.Store, tmp_path: Path
) -> None:
    """In a directory made for it, resolving to itself and never to the store."""
    path = tmp_path / "made" / "bin" / "cargo"
    assert own.plant(path, HELLO) == path
    assert said(path) == "hello\n"
    assert stat.S_ISREG(path.lstat().st_mode)
    assert path.resolve() == tmp_path.resolve() / "made" / "bin" / "cargo"


def test_planting_again_replaces_the_program_at_that_path_alone(
    own: standins.Store, tmp_path: Path
) -> None:
    """The other path that has the first text keeps it."""
    kept = own.plant(tmp_path / "kept", HELLO)
    replaced = own.plant(tmp_path / "replaced", HELLO)
    own.plant(replaced, GOODBYE)
    assert (said(kept), said(replaced)) == ("hello\n", "goodbye\n")


def test_a_planted_program_refuses_a_write(own: standins.Store, tmp_path: Path) -> None:
    """A row cannot change the program every other row runs."""
    path = own.plant(tmp_path / "cargo", HELLO)
    with pytest.raises(PermissionError):
        path.write_text(GOODBYE)
    assert said(path) == "hello\n"
