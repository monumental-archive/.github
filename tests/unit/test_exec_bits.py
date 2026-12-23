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

    def track(self, name: str, *, mode: int = 0o755) -> None:
        """Write a script with this mode and stage it."""
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/usr/bin/env bash\n")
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


def test_a_link_is_not_an_executable_script(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tracked link named `.sh` is a mode 120000, not 100755."""
    tree.track("a.sh")
    (tree.dir / "b.sh").symlink_to("a.sh")
    tree.git("add", "--", "b.sh")
    assert judged(capfd) == (1, "", f"{MISSING} b.sh(120000)\n{DETAIL}")


def test_a_name_with_glob_characters_is_its_own_mode(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """`[ab].sh` is asked as a name, never as a pattern matching `a.sh`."""
    tree.track("[ab].sh", mode=0o644)
    tree.track("a.sh")
    assert judged(capfd) == (1, "", f"{MISSING} [ab].sh(100644)\n{DETAIL}")


def test_vendor_and_other_files_are_not_judged(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only `*.sh` outside `vendor/` is a script here."""
    tree.track("a.sh")
    tree.track("vendor/lib/x.sh", mode=0o644)
    tree.track("tool.py", mode=0o644)
    assert judged(capfd) == (0, "lint:exec-bits: 1 scripts executable\n", "")


def test_no_scripts_is_skipped(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    flushed: Callable[[], support.Flushed],
) -> None:
    """A repository with no shell scripts skips, by name."""
    tree.track("tool.py", mode=0o644)
    said = flushed()
    assert judged(capfd) == (0, "", "")
    assert (
        said.at
        == [said.getvalue()]
        == ["lint:exec-bits: no shell scripts tracked, skipped\n"]
    )


def test_a_name_with_a_tab_or_a_leading_dash_is_its_own_mode(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tab in a name splits nothing; `-x.sh` is a path after `--`, never a flag."""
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
    """Outside a repository `git ls-files` fails: raised, never read as no mode."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not read the scripts' modes \(exit 128\): ",
    ):
        exec_bits.modes(["a.sh"])


def test_the_help_says_what_the_lint_holds(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then the docstring's first line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        exec_bits.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[0] == "usage: belt exec-bits [-h]", said[0]
    assert "lint:exec-bits: every tracked shell script is executable." in said
