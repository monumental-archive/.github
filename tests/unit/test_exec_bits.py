"""Table tests for `lint:exec-bits`: belt/exec_bits.py, in process (#2191).

fix:shell once recreated a release script without its mode, a workflow
exec'd it by path, and the v1.5.0 publish died with exit 126 after its
immutable tag. Each row plants a git tree, stands in it, and calls the
command's `main`; each branch's message is asserted whole.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import exec_bits, tracked

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

TASK = "lint:exec-bits"
BASH = b"#!/usr/bin/env bash\n"
MISSING = "lint:exec-bits: tracked scripts missing the executable bit:"
DETAIL = (
    "  workflows exec these by path; a lost mode is exit 126 after the tag\n"
    "  fix with: chmod +x <file> && git add <file>\n"
)


class Tree:
    """A planted repository, stood in by the row."""

    def __init__(self, root: Path, *, env: support.Env) -> None:
        """Hold the tree's directory, and its environment, homed beside it."""
        self.dir = root
        self.env = env(root.parent / "home")

    def git(self, *args: str) -> None:
        """Run git in the tree."""
        subprocess.run(
            ["git", *args], cwd=self.dir, env=self.env, capture_output=True, check=True
        )

    def track(self, name: str, *, mode: int = 0o755, opening: bytes = BASH) -> None:
        """Write a file with this opening and mode, a bash script's, and stage it."""
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(opening)
        path.chmod(mode)
        self.git("add", "--", name)


@pytest.fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Tree:
    """Plant an empty repository and stand in it.

    Returns:
        The tree.

    """
    root = tmp_path / "repo"
    root.mkdir()
    planted = Tree(root, env=env)
    for name, value in planted.env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(root)
    as_task(TASK)
    planted.git("init", "-q")
    return planted


def judged(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command in the tree.

    Returns:
        Its status, standard output and standard error.

    """
    status = exec_bits.main([])
    out, err = capfd.readouterr()
    return status, out, err


def test_executable_scripts_are_counted(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every script at 100755, a name with a space among them: green."""
    tree.track("a.sh")
    tree.track("release/with space.sh")
    assert judged(capfd) == (0, "lint:exec-bits: 2 scripts executable\n", "")


def test_a_script_without_the_bit_is_red_with_its_mode(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each script at 100644 is named with its mode, in the index's order."""
    tree.track("b.sh", mode=0o644)
    tree.track("a.sh")
    tree.track("c d.sh", mode=0o644)
    assert judged(capfd) == (1, "", f"{MISSING} b.sh(100644) c d.sh(100644)\n{DETAIL}")


def test_the_index_mode_is_judged_not_the_disk(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Executable on disk, 100644 in the index: the tag carries the index."""
    tree.track("a.sh")
    tree.git("update-index", "--chmod=-x", "a.sh")
    assert judged(capfd) == (1, "", f"{MISSING} a.sh(100644)\n{DETAIL}")


def test_a_task_file_without_the_bit_is_red_with_its_mode(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A task file has no extension, and mise lists none that lost its mode (#3103)."""
    tree.track("mise-tasks/lint/docs", mode=0o644)
    tree.track("mise-tasks/lint/ok")
    assert judged(capfd) == (1, "", f"{MISSING} mise-tasks/lint/docs(100644)\n{DETAIL}")


def test_a_program_in_any_language_is_judged(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The rule is about what is run by path, not about shell."""
    tree.track("tool.py", mode=0o644, opening=b"#!/usr/bin/env python3\n")
    assert judged(capfd) == (1, "", f"{MISSING} tool.py(100644)\n{DETAIL}")


@pytest.mark.parametrize(
    "opening",
    [b"#! /bin/sh\n", b"#!\t /bin/sh\n", b"#!/bin/sh", b"#!/bin/sh\n\xff\n"],
    ids=["space", "tab", "no newline", "not text"],
)
def test_every_spelling_of_a_shebang_is_read(
    tree: Tree, capfd: pytest.CaptureFixture[str], opening: bytes
) -> None:
    """Blanks may follow `#!`, and the bytes are never decoded."""
    tree.track("run", mode=0o644, opening=opening)
    assert judged(capfd) == (1, "", f"{MISSING} run(100644)\n{DETAIL}")


def test_a_file_with_no_shebang_is_not_judged(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """What follows `#!` and its blanks is an absolute path on line 1, or no shebang."""
    tree.track("a.sh")
    tree.track("lib.sh", mode=0o644, opening=b"# shellcheck shell=bash\n")
    tree.track("main.rs", mode=0o644, opening=b"#![no_std]\n")
    tree.track("comment", mode=0o644, opening=b"# /bin/sh\n")
    tree.track("next-line", mode=0o644, opening=b"#!\n/bin/sh\n")
    tree.track("form-feed", mode=0o644, opening=b"#!\f/bin/sh\n")
    tree.track("relative", mode=0o644, opening=b"#!X11/bin/sh\n")
    tree.track("empty", mode=0o644, opening=b"")
    assert judged(capfd) == (0, "lint:exec-bits: 1 scripts executable\n", "")


def test_a_link_is_not_judged(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A link holds no shebang: its target is the one file counted."""
    tree.track("a.sh")
    (tree.dir / "b.sh").symlink_to("a.sh")
    tree.git("add", "--", "b.sh")
    assert judged(capfd) == (0, "lint:exec-bits: 1 scripts executable\n", "")


def test_a_file_deleted_from_the_working_tree_is_not_judged(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked, with no bytes left to read: passed over, not a crash."""
    tree.track("a.sh")
    tree.track("gone.sh", mode=0o644)
    (tree.dir / "gone.sh").unlink()
    assert judged(capfd) == (0, "lint:exec-bits: 1 scripts executable\n", "")


def test_a_name_with_glob_characters_is_its_own_mode(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """`[ab].sh` is judged as a name, never as a pattern matching `a.sh`."""
    tree.track("[ab].sh", mode=0o644)
    tree.track("a.sh")
    assert judged(capfd) == (1, "", f"{MISSING} [ab].sh(100644)\n{DETAIL}")


def test_vendor_is_not_judged(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A script under `vendor/` is its upstream's."""
    tree.track("a.sh")
    tree.track("vendor/lib/x.sh", mode=0o644)
    assert judged(capfd) == (0, "lint:exec-bits: 1 scripts executable\n", "")


def test_no_scripts_is_skipped(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    flushed: Callable[[], support.Flushed],
) -> None:
    """A repository with no file that opens with a shebang skips, by name."""
    tree.track("tool.py", mode=0o644, opening=b"import sys\n")
    said = flushed()
    assert judged(capfd) == (0, "", "")
    assert (
        said.at
        == [said.getvalue()]
        == ["lint:exec-bits: no file with a shebang tracked, skipped\n"]
    )


def test_a_name_with_a_tab_or_a_leading_dash_is_its_own_mode(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tab in a name splits nothing, and `-x.sh` is a path, never a flag."""
    tree.track("a\tb.sh", mode=0o644)
    tree.track("-x.sh", mode=0o644)
    tree.track("c.sh")
    assert judged(capfd) == (
        1,
        "",
        f"{MISSING} -x.sh(100644) a\tb.sh(100644)\n{DETAIL}",
    )


def test_a_git_that_cannot_answer_ends_the_lint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Outside a repository `git ls-files` fails: raised, never read as no script."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not list the tracked files' modes \(exit 128\): ",
    ):
        exec_bits.main([])
