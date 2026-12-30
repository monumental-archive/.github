"""mise delivers the belt to a repository by its own mechanisms (#3459).

Each row is a scratch repository whose `mise.toml` includes the canon's
tools and tasks by local path, as the canon's own does, and whose
settings are the file the canon writes and nowhere else (#3598), run
under the real mise. The run installs
nothing and reads no network: the tools are the suite's, on PATH. What
a `git::` entry adds, the fetch, is mise's, and the one row that names
one shows what `experimental = true` is for: without it mise skips the
entry before it fetches. The repository is a whole one, with the
files of mise's the canon writes; and, as this canon's tree is not among
the ones mise fetched, the local config lint:scaffold-assembly writes,
which opens it to a cached lint's sandbox (#3462).

One row takes the belt as a repository of the org does (#3860): its
`mise.toml` is what fix:canon-files writes, and mise fetches the belt at
the gate stub's commit, from a scratch repository git reads the canon's
address as.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import canon_files, mise_config, mise_tasks, scaffold_assembly
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from tests.support import shared as support

CANON = repo_support.CANON
BASE = CANON / "mise" / "include" / "base.toml"
TASKS = CANON / "mise" / "tasks"
REMOTE = (
    "git::https://github.com/monumental-archive/.github.git//mise/tasks?ref=" + "0" * 40
)
OWN = """#!/usr/bin/env bash
set -euo pipefail
"""


class Repository:
    """A scratch repository that takes the belt by include."""

    def __init__(self, tree: Path, env: dict[str, str]) -> None:
        """Track the configs, the canon's lock and two tasks of its own."""
        self.tree = tree
        self.env = env
        self.config(str(TASKS))
        (tree / "mise.lock").write_bytes((CANON / "mise.lock").read_bytes())
        self.settings = tree / canon_files.SETTINGS
        self.settings.parent.mkdir(parents=True)
        written = (canon_files.SETTINGS, ".miserc.toml", mise_config.PLATFORM_CONFIG)
        for name in written:
            (tree / name).write_bytes((CANON / "scaffold" / name).read_bytes())
        self.task("lint/own", "echo own lint")
        self.task("asks", "mise run belt -- no-such-command")
        self.git("init", "-q")
        self.git("add", "-A")
        (tree / scaffold_assembly.LOCAL).write_text(
            scaffold_assembly.opened(CANON, CANON)
        )

    def config(self, tasks: str) -> None:
        """Write the repository's `mise.toml`, which sets nothing of mise's."""
        (self.tree / "mise.toml").write_text(
            f'include = ["{BASE}"]\n'
            f'[task_config]\nincludes = ["{tasks}", "mise-tasks"]\n'
        )

    def task(self, name: str, body: str) -> None:
        """Write one of the repository's own tasks."""
        path = self.tree / "mise-tasks" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{OWN}{body}\n")
        path.chmod(0o755)

    def git(self, *args: str) -> None:
        """Run git in the tree."""
        subprocess.run(["git", *args], cwd=self.tree, env=self.env, check=True)

    def mise(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Run mise in the tree.

        Returns:
            The finished run.

        """
        return subprocess.run(
            ["mise", *args],
            cwd=self.tree,
            env=self.env,
            capture_output=True,
            text=True,
        )

    def tasks(self) -> set[str]:
        """List the tasks mise finds, hidden ones included.

        Returns:
            Their names.

        """
        return set(mise_tasks.tasks(cwd=self.tree, env=self.env))


@pytest.fixture
def repository(tmp_path: Path, env: support.Env) -> Repository:
    """Give each row its own repository.

    Returns:
        The row's Repository.

    """
    tree = tmp_path / "repository"
    (tmp_path / "conf").mkdir()
    tree.mkdir()
    given = env(
        tmp_path / "home",
        MISE_CONFIG_DIR=str(tmp_path / "conf"),
        MISE_TRUSTED_CONFIG_PATHS=str(tmp_path),
        MISE_CEILING_PATHS=str(tmp_path),
        # Where the suite's own Python is: the sandbox opens mise's installs,
        # and with a home of the row's own would look for them there.
        MISE_INSTALLS_DIR=str(Path(sys.base_prefix).parents[1]),
        MISE_OFFLINE="1",
        MISE_TASK_RUN_AUTO_INSTALL="false",
    )
    return Repository(tree, given)


def test_a_repository_sees_the_belts_tasks_beside_its_own(
    repository: Repository,
) -> None:
    """Every belt task by its name, and the two the repository defines."""
    assert repository.tasks() == {*mise_config.belt_tasks(), "lint:own", "asks"}


def test_mise_reads_the_config_the_canon_writes(
    repository: Repository,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The belt's tasks at the gate stub's commit, and the repository's (#3860)."""
    monkeypatch.chdir(CANON)
    belt = tmp_path / "canon"
    sha = scaffold_assembly.served(belt)
    tree = repository.tree
    (tree / ".github/workflows").mkdir(parents=True)
    canon = "monumental-archive/.github"
    (tree / ".github/workflows/ci.yml").write_text(
        f"jobs:\n  ci:\n    uses: {canon}/.github/workflows/ci.yml@{sha} # v0.0.0\n"
    )
    (tree / canon_files.VALUES).write_text(
        'default-branch = "main"\n[workflows."ci.yml"]\n'
    )
    own = '[env]\nOWN = "kept"\n'
    (tree / "mise.toml").write_text(f"{canon_files.MARKER}\n{own}")
    repository.git("add", "-A")
    monkeypatch.chdir(tree)
    assert canon_files.main(["fix"]) == 0
    config = mise_config.read(tree / "mise.toml")
    address = f"git::https://github.com/{canon}.git//mise"
    assert config.include == [f"{address}/include/base.toml?ref={sha}"]
    assert config.task_includes == [f"{address}/tasks?ref={sha}", "mise-tasks"]
    repository.env |= scaffold_assembly.GIT | scaffold_assembly.fetching(belt)
    assert repository.tasks() == {*mise_config.belt_tasks(), "lint:own", "asks"}
    assert repository.mise("env", "--json").stdout.count('"OWN": "kept"') == 1


def test_mise_reads_the_settings_from_the_canons_file(repository: Repository) -> None:
    """The belt's tasks are there under it, and mise refuses them all without.

    Without it a new repository has no file for Linux either, which the fixer
    writes, and which states the template too.
    """
    listed = repository.mise("tasks", "ls")
    assert (listed.returncode, listed.stderr) == (0, "")
    assert "lint:typos" in [line.split()[0] for line in listed.stdout.splitlines()]
    said = repository.mise("settings", "get", "experimental").stdout
    assert said == "true\n"
    unwritten = (
        canon_files.SETTINGS,
        mise_config.PLATFORM_CONFIG,
        scaffold_assembly.LOCAL,
    )
    for name in unwritten:
        (repository.tree / name).unlink()
    refused = repository.mise("tasks", "ls")
    assert refused.returncode == 1
    assert "extends template 'cached' which was not found" in refused.stderr
    assert repository.mise("settings", "get", "experimental").stdout == "false\n"


def test_a_belt_lint_runs_from_the_included_tree(repository: Repository) -> None:
    """A lint of the belt's, in the canon's tree, judges the repository's files."""
    script = repository.tree / "script.sh"
    script.write_text(OWN)
    repository.git("add", "script.sh")
    done = repository.mise("run", "lint:exec-bits")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "script.sh" in done.stderr


def test_ci_lint_collects_every_lint(repository: Repository) -> None:
    """The belt's `lint:*` and the repository's own, by one wildcard."""
    lints = {name for name in repository.tasks() if name.startswith("lint:")}
    done = repository.mise("run", "--dry-run", "ci:lint")
    assert done.returncode == 0, done.stderr
    said = done.stdout + done.stderr
    assert {name for name in lints if f"[{name}]" not in said} == set()


def test_a_task_of_the_repository_reaches_the_belt_through_belt(
    repository: Repository,
) -> None:
    """`mise run belt` starts the launcher in the included tree."""
    done = repository.mise("run", "asks")
    assert done.returncode != 0
    assert "belt: error: unknown command 'no-such-command'" in done.stderr


def test_with_experimental_off_the_belts_tasks_are_absent(
    repository: Repository,
) -> None:
    """Mise skips the `git::` entry, and says so; the repository's stay."""
    settings = repository.settings.read_text()
    off = settings.replace("experimental = true\n", "experimental = false\n")
    repository.settings.write_text(off)
    repository.config(REMOTE)
    assert repository.tasks() == {"lint:own", "asks"}
    said = repository.mise("tasks", "ls").stderr
    assert "experimental" in said
    assert "mise WARN" in said


def test_no_task_file_is_misread(repository: Repository) -> None:
    """Mise takes a comment that opens with its name for a header line."""
    assert not repository.mise("tasks", "ls", "--hidden").stderr
