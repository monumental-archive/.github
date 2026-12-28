"""A cached lint is skipped only while nothing it reads has changed (#3462).

Each row runs a lint under the real mise, in a scratch repository that
includes the lint's tree as a repository includes the belt, by a local
path (the canon's own case) or by a `git::` URL at a commit. The lint is
named `lint:toml` and carries that lint's own `#MISE` lines, read from
the belt, so a header that drops its sandbox, its sources or its key is
red here; its body reads what the row says, and the file beside it
stands for the belt's Python.

mise prints a skipped task's log again, so what tells a skip from a run
is mise's own word, never what the lint printed.

The sandbox is Linux's (mise runs the task without it elsewhere), so the
one row about a refused read runs there.
"""

import re
import subprocess
import sys
from typing import TYPE_CHECKING, NamedTuple

import pytest

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

LINT = "mise/tasks/lint/toml"
# The one file of the belt the planted body reads, from the tree its task
# file sits in, as the belt's own body finds the package.
BESIDE = "belt/package.py"
SKIPPED = "sources up-to-date, skipping"
RAN = "cache miss: "
# A canon no network answers for: git reads it from the scratch clone.
CANON_URL = "https://canon.invalid/canon"
LINUX = pytest.mark.skipif(
    sys.platform != "linux", reason="mise sandboxes a cached task on Linux only"
)


class Said(NamedTuple):
    """How a run of the lint ended, and what mise and the lint printed."""

    status: int
    text: str


class Trees:
    """A scratch canon that holds the lint, and a repository that runs it."""

    def __init__(self, top: Path, env: support.Env) -> None:
        """Make both repositories, and git's word for where the canon is."""
        self.canon = top / "canon"
        self.repo = top / "repo"
        config = top / "gitconfig"
        config.write_text(f'[url "{self.canon}"]\n\tinsteadOf = {CANON_URL}.git\n')
        self.env = env(
            home=str(top / "home"),
            GIT_CONFIG_GLOBAL=str(config),
            MISE_CEILING_PATHS=str(top),
            MISE_TRUSTED_CONFIG_PATHS=str(top),
            MISE_GIX="false",
            MISE_LIBGIT2="false",
            MISE_YES="1",
        )
        for tree in (self.canon, self.repo):
            tree.mkdir()
            self.git(tree, "init", "-q")

    def git(self, tree: Path, *args: str) -> str:
        """Run git in one of the trees.

        Returns:
            What it printed.

        """
        done = subprocess.run(
            ["git", *args],
            cwd=tree,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    def write(self, tree: Path, files: dict[str, str]) -> str:
        """Write files in a tree and commit it.

        Returns:
            The commit.

        """
        for name, text in files.items():
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            path.chmod(0o755 if name == LINT else 0o644)
        self.git(tree, "add", "-A")
        self.git(tree, "commit", "-q", "-m", "plant")
        return self.git(tree, "rev-parse", "HEAD")

    def lint(self, tree: Path) -> Said:
        """Run the lint in a tree.

        Returns:
            How it ended.

        """
        done = subprocess.run(
            ["mise", "run", "lint:toml"],
            cwd=tree,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        return Said(done.returncode, re.sub(r"\x1b\[[0-9;]*m", "", done.stdout))


def include(tasks: str) -> dict[str, str]:
    """Write the config of a repository that takes the tasks from there.

    Returns:
        The config, by its name.

    """
    return {
        "mise.toml": "[settings]\nexperimental = true\n"
        f'[task_config]\nincludes = ["{tasks}"]\n'
    }


def lint_reading(name: str) -> str:
    """Write a lint with lint:toml's own header, which reads one named file.

    Returns:
        The task file's text.

    """
    text = (repo_support.CANON / LINT).read_text()
    header = [line for line in text.splitlines() if line.startswith("#MISE ")]
    return "\n".join([
        "#!/usr/bin/env bash",
        *header,
        "set -euo pipefail",
        # cat, whose status ends the lint: a read inside `echo` would not.
        'cat "${MISE_TASK_DIR:?}/../../../' + BESIDE + f'" "{name}"',
        "git ls-files",
        "",
    ])


@pytest.fixture
def trees(tmp_path: Path, env: support.Env) -> Trees:
    """Give the row an empty canon and an empty repository.

    Returns:
        The two trees.

    """
    return Trees(tmp_path, env)


@pytest.fixture
def own(trees: Trees) -> Trees:
    """Give the row a canon that lints itself, its lint run once.

    Returns:
        The two trees.

    """
    trees.write(
        trees.canon,
        {
            LINT: lint_reading("a.toml"),
            BESIDE: "beside one\n",
            "a.toml": "a = 1\n",
            "notes.md": "one\n",
            **include("mise/tasks"),
        },
    )
    first = trees.lint(trees.canon)
    assert first.status == 0, first.text
    assert RAN in first.text
    assert "a = 1" in first.text
    return trees


def test_a_cached_lint_is_skipped_when_nothing_it_reads_changed(own: Trees) -> None:
    """A file the lint does not declare changes: the lint does not run."""
    own.write(own.canon, {"notes.md": "two\n"})
    again = own.lint(own.canon)
    assert again.status == 0, again.text
    assert SKIPPED in again.text
    assert RAN not in again.text


@pytest.mark.parametrize(
    ("files", "printed"),
    [
        pytest.param({"a.toml": "a = 2\n"}, "a = 2", id="a source changes"),
        pytest.param({"new.md": ""}, "new.md", id="a file is tracked"),
        pytest.param(
            {BESIDE: "beside two\n"}, "beside two", id="the canon's own belt changes"
        ),
    ],
)
def test_it_runs_again_when_what_it_reads_changes(
    own: Trees, files: dict[str, str], printed: str
) -> None:
    """The lint runs, and reports what is there now."""
    own.write(own.canon, files)
    again = own.lint(own.canon)
    assert again.status == 0, again.text
    assert RAN in again.text
    assert printed in again.text


def test_a_new_canon_ref_with_the_same_task_file_runs_it_again(trees: Trees) -> None:
    """Only the file beside the task differs between the two canon commits."""

    def pinned(sha: str) -> None:
        tasks = f"git::{CANON_URL}.git//mise/tasks?ref={sha}"
        trees.write(trees.repo, include(tasks))

    before = trees.write(
        trees.canon, {LINT: lint_reading("a.toml"), BESIDE: "beside one\n"}
    )
    after = trees.write(trees.canon, {BESIDE: "beside two\n"})
    trees.write(trees.repo, {"a.toml": "a = 1\n"})
    pinned(before)
    first = trees.lint(trees.repo)
    assert first.status == 0, first.text
    assert "beside one" in first.text
    assert SKIPPED in trees.lint(trees.repo).text
    pinned(after)
    moved = trees.lint(trees.repo)
    assert moved.status == 0, moved.text
    assert RAN in moved.text
    assert "beside two" in moved.text


@LINUX
def test_a_lint_that_reads_a_file_it_does_not_declare_fails_and_is_not_cached(
    own: Trees,
) -> None:
    """The read is refused each time, so no result is kept to be wrong later."""
    own.write(own.canon, {LINT: lint_reading("notes.md")})
    for _ in range(2):
        said = own.lint(own.canon)
        assert said.status != 0, said.text
        assert "notes.md: Permission denied" in said.text
        assert RAN in said.text
