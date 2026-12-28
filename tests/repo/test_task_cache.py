"""A cached lint is skipped only while nothing it reads has changed (#3462).

Each row runs lints under the real mise, in a scratch repository that
includes their tree as a repository includes the belt, by a local path
(the canon's own case) or by a `git::` URL at a commit. A lint carries
the `#MISE` lines of the belt's lint of its name, so a header that drops
its sandbox, its sources or its key is red here; its body reads what the
row says, and the file beside it stands for the belt's Python. The rows
run lint:toml, and the row about the canon's ref every cached lint.

One row runs the step of ci.yml that keeps what the default branch saves
to what its own run used.

mise prints a skipped task's log again, so what tells a skip from a run
is mise's own word, never what the lint printed.

The sandbox is Linux's (mise runs the task without it elsewhere), so the
one row about a refused read runs there.
"""

import os
import re
import subprocess
import sys
import time
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import mise_config, workflow_yaml
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

LINTS = "mise/tasks/lint/"
LINT = f"{LINTS}toml"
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
        # Where mise keeps its cache on Linux, and so where ci.yml and the
        # headers say it is; macOS's own place is another.
        self.cache = top / "home" / ".cache" / "mise"
        config = top / "gitconfig"
        config.write_text(f'[url "{self.canon}"]\n\tinsteadOf = {CANON_URL}.git\n')
        self.env = env(
            home=str(top / "home"),
            MISE_CACHE_DIR=str(self.cache),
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
            path.chmod(0o755 if name.startswith(LINTS) else 0o644)
        self.git(tree, "add", "-A")
        self.git(tree, "commit", "-q", "-m", "plant")
        return self.git(tree, "rev-parse", "HEAD")

    def lint(self, tree: Path, task: str = "lint:toml") -> Said:
        """Run a lint in a tree, or every lint a pattern names.

        Returns:
            How it ended.

        """
        done = subprocess.run(
            ["mise", "run", task],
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


def lint_reading(*names: str, lint: str = LINT) -> str:
    """Write a lint with a belt lint's own header, which reads the named files.

    Returns:
        The task file's text.

    """
    text = (repo_support.CANON / lint).read_text()
    header = [line for line in text.splitlines() if line.startswith("#MISE ")]
    return "\n".join([
        "#!/usr/bin/env bash",
        *header,
        "set -euo pipefail",
        # cat, whose status ends the lint: a read inside `echo` would not.
        'cat "${MISE_TASK_DIR:?}/../../../' + BESIDE + '"',
        *(f'cat "{name}"' for name in names),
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


def test_it_runs_again_when_a_source_changes(own: Trees) -> None:
    """The lint runs, and reports what is there now."""
    own.write(own.canon, {"a.toml": "a = 2\n"})
    again = own.lint(own.canon)
    assert again.status == 0, again.text
    assert RAN in again.text
    assert "a = 2" in again.text


def test_in_the_canons_own_tree_a_change_under_belt_runs_it_again(own: Trees) -> None:
    """The task file is as it was; the belt beside it is not."""
    own.write(own.canon, {BESIDE: "beside two\n"})
    again = own.lint(own.canon)
    assert again.status == 0, again.text
    assert RAN in again.text
    assert "beside two" in again.text


def test_a_file_newly_tracked_its_content_as_before_runs_it_again(own: Trees) -> None:
    """No source changes, but the list of tracked files a lint asks git for does."""
    (own.canon / "new.md").write_text("as before\n")
    assert SKIPPED in own.lint(own.canon).text
    own.git(own.canon, "add", "new.md")
    again = own.lint(own.canon)
    assert again.status == 0, again.text
    assert RAN in again.text
    assert "new.md" in again.text


def test_every_cached_lint_runs_again_at_another_ref_of_the_canon(trees: Trees) -> None:
    """Only the file beside the tasks differs between the two canon commits."""
    cached = [
        name for name, task in mise_config.belt_tasks().items() if "cache" in task
    ]
    files = [f"mise/tasks/{name.replace(':', '/')}" for name in cached]
    lints = {file: lint_reading(lint=file) for file in files}
    before = trees.write(trees.canon, {**lints, BESIDE: "beside one\n"})
    after = trees.write(trees.canon, {BESIDE: "beside two\n"})
    trees.write(trees.repo, {"a.toml": "a = 1\n"})

    def pin(sha: str) -> None:
        tasks = f"git::{CANON_URL}.git//mise/tasks?ref={sha}"
        trees.write(trees.repo, include(tasks))

    def ends() -> list[tuple[str, str]]:
        said = trees.lint(trees.repo, "lint:*")
        assert said.status == 0, said.text
        words = rf"^\[(lint:[\w-]+)\] ({RAN}|{SKIPPED})"
        return sorted(re.findall(words, said.text, re.MULTILINE))

    pin(before)
    assert ends() == [(name, RAN) for name in sorted(cached)]
    assert ends() == [(name, SKIPPED) for name in sorted(cached)]
    pin(after)
    assert ends() == [(name, RAN) for name in sorted(cached)]


def test_the_default_branch_keeps_only_the_results_its_run_used(own: Trees) -> None:
    """A result no lint used since the row began is gone, and a used one is not."""
    (prune,) = [
        run
        for step in workflow_yaml.steps(
            workflow_yaml.jobs(
                workflow_yaml.document(repo_support.CANON / ".github/workflows/ci.yml")
            )["gate"]
        )
        if "mise cache prune" in (run := str(step.get("run", "")))
    ]
    results = own.cache / "task-artifacts"
    (used,) = results.rglob("*.json")
    dead = used.with_name(f"{'0' * len(used.stem)}.json")
    dead.write_bytes(used.read_bytes())
    start = int(time.time())
    # Both are older than the row, as what it restored is.
    for result in (used, dead):
        os.utime(result, (start - 60, start - 60))
    assert SKIPPED in own.lint(own.canon).text
    subprocess.run(
        ["bash", "-euo", "pipefail", "-c", prune],
        cwd=own.canon,
        env=own.env | {"LINTS_START": str(start)},
        check=True,
    )
    assert list(results.rglob("*.json")) == [used]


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
