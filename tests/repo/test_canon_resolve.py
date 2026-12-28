"""The canon action's first step, every branch (#1386, #3459).

`.github/actions/canon/resolve.sh` names the tree
`$/.github/actions/canon` resolved from, and its ref. It finds that tree
from its own location, so each row plants a tree, copies the shipped
script into the tree's `.github/actions/canon/`, and runs it there under
bash.
"""

import os
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import mise_config
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

CANON = "example-org/.github"
SHA = "0123456789abcdef0123456789abcdef01234567"
PINNED = "_actions/example-org/.github/v1.69.0"
NO_SHAPE = "not an _actions path and not a canon self-call"

# Git Bash's own program: it keeps what it was asked, and gives the row's
# answer.
CYGPATH = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "${CYGPATH_ASKED}"
printf '%s\\n' "${CYGPATH_ANSWER}"
"""


class Resolve:
    """One planted run: where the tree sat, and what the step said."""

    def __init__(
        self, tmp_path: Path, canon: repo_support.Canon, env: support.Env
    ) -> None:
        """Give the row a workspace and a step output file."""
        self.tmp = tmp_path
        self.canon = canon
        self.env = env
        self.workspace = tmp_path / "workspace"
        self.workspace.mkdir()
        self.output = tmp_path / "github-output"
        self.output.write_text("")

    def plant(self, where: str) -> Path:
        """Plant a tree with the shipped script where the action keeps it.

        Returns:
            The tree's root.

        """
        root = self.tmp / where
        self.canon(root, ".github/actions/canon")
        return root

    def run(
        self, root: Path, repository: str, **overrides: str
    ) -> subprocess.CompletedProcess[str]:
        """Run the planted script as the action does.

        Returns:
            The run.

        """
        given = {
            "CANON_REPOSITORY": CANON,
            "GITHUB_REPOSITORY": repository,
            "GITHUB_SHA": SHA,
            "GITHUB_OUTPUT": str(self.output),
            "RUNNER_OS": "Linux",
        }
        return subprocess.run(
            ["bash", str(root / ".github/actions/canon/resolve.sh")],
            env=self.env(**given | overrides),
            cwd=self.workspace,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )


@pytest.fixture
def resolve(tmp_path: Path, canon: repo_support.Canon, env: support.Env) -> Resolve:
    """Give each row its own Resolve.

    Returns:
        The row's Resolve.

    """
    return Resolve(tmp_path, canon, env)


@pytest.mark.parametrize(
    ("where", "repository", "ref"),
    [
        pytest.param(PINNED, "someone/consumer", "v1.69.0", id="a caller's pin"),
        pytest.param("work/.github", CANON, SHA, id="the canon calling itself"),
    ],
)
def test_the_tree_and_its_ref_are_named(
    where: str, repository: str, ref: str, resolve: Resolve
) -> None:
    """Both outputs, and nothing written in the job's workspace.

    A pinned ref is the path segment under `_actions`; in the canon the
    tree is the running commit's.
    """
    root = resolve.plant(where)
    done = resolve.run(root, repository)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout == f"canon resolved: {ref} at {root}\n"
    assert resolve.output.read_text() == f"ref={ref}\npath={root}\n"
    assert not list(resolve.workspace.iterdir())


@pytest.fixture
def cygpath(tmp_path: Path, store: standins.Store) -> dict[str, str]:
    """Put a stand-in `cygpath` first on PATH.

    Its answer is another spelling of the tree under `d`: a link beside
    it, named as Windows names the drive.

    Returns:
        The variables a run is given to find it.

    """
    (tmp_path / "D:").symlink_to(tmp_path / "d")
    program = store.plant(tmp_path / "bin" / "cygpath", CYGPATH)
    return {
        "PATH": f"{program.parent}:{os.environ['PATH']}",
        "CYGPATH_ASKED": str(tmp_path / "asked"),
        "CYGPATH_ANSWER": str(tmp_path / "D:" / PINNED),
    }


def test_on_windows_the_tree_is_named_as_windows_reads_it(
    resolve: Resolve, cygpath: dict[str, str]
) -> None:
    """Git Bash's `/d/a/…` is read by its own programs alone (#3573)."""
    root = resolve.plant(f"d/{PINNED}")
    done = resolve.run(root, "someone/consumer", RUNNER_OS="Windows", **cygpath)
    assert done.returncode == 0, done.stdout + done.stderr
    named = cygpath["CYGPATH_ANSWER"]
    assert done.stdout == f"canon resolved: v1.69.0 at {named}\n"
    assert resolve.output.read_text() == f"ref=v1.69.0\npath={named}\n"
    assert (resolve.tmp / "asked").read_text() == f"--mixed\n{root}\n"


@pytest.mark.parametrize("system", ["Linux", "macOS"])
def test_off_windows_no_cygpath_is_started(
    system: str, resolve: Resolve, cygpath: dict[str, str]
) -> None:
    """Elsewhere the tree has one spelling, and it is `pwd`'s."""
    root = resolve.plant(f"d/{PINNED}")
    done = resolve.run(root, "someone/consumer", RUNNER_OS=system, **cygpath)
    assert done.returncode == 0, done.stdout + done.stderr
    assert resolve.output.read_text() == f"ref=v1.69.0\npath={root}\n"
    assert not (resolve.tmp / "asked").exists()


def test_another_repository_off_an_actions_path_is_refused(resolve: Resolve) -> None:
    """A shape the action does not understand is refused, not guessed."""
    root = resolve.plant("work/consumer")
    done = resolve.run(root, "someone/consumer")
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stderr == (
        f"::error::resolve.sh: canon action resolved to '{root}' in"
        f" someone/consumer — {NO_SHAPE}\n"
    )
    assert not resolve.output.read_text()


def test_an_actions_path_of_another_repository_is_refused(resolve: Resolve) -> None:
    """Only the canon's own `_actions` segment names a pinned ref."""
    done = resolve.run(
        resolve.plant("_actions/someone/fork/v1.0.0"), "someone/consumer"
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert NO_SHAPE in done.stderr
    assert not resolve.output.read_text()


def test_a_tree_with_no_belt_is_refused(resolve: Resolve) -> None:
    """A tree with no mise/include/base.toml is not a canon tree."""
    root = resolve.plant(PINNED)
    shutil.rmtree(root / "mise")
    done = resolve.run(root, "someone/consumer")
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stdout == (
        "::error::the resolved canon tree has no mise/include/base.toml or"
        " mise/findings.sh — not a canon tree\n"
        f"  resolved: {root}\n"
    )
    assert not resolve.output.read_text()


@pytest.mark.parametrize(
    ("name", "message"),
    [
        (
            "CANON_REPOSITORY",
            "CANON_REPOSITORY must be set (action.yml passes the canon repository)",
        ),
        ("GITHUB_REPOSITORY", "parameter null or not set"),
        ("GITHUB_SHA", "parameter null or not set"),
        ("GITHUB_OUTPUT", "parameter null or not set"),
        ("RUNNER_OS", "parameter null or not set"),
    ],
)
def test_an_empty_input_is_refused_by_name(
    name: str, message: str, resolve: Resolve
) -> None:
    """Every input is required: with one empty, nothing is guessed."""
    done = resolve.run(resolve.plant(PINNED), "someone/consumer", **{name: ""})
    assert done.returncode != 0
    assert f"{name}: {message}\n" in done.stderr
    assert not resolve.output.read_text()


def test_no_template_of_the_belts_runs_a_shell() -> None:
    """So a Windows job states no inline shell for them (#3420, #3459).

    mise runs a template's `exec` under `cmd /c` there, which reads none
    of the canon's shell, and no job of the canon's own gate runs on
    Windows to show it.
    """
    base = (repo_support.MISE / "include" / "base.toml").read_text()
    tasks = mise_config.belt_tasks()
    assert tasks
    assert "exec(" not in base
    assert [name for name, task in tasks.items() if "exec(" in str(task)] == []
