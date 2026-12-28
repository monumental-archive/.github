"""The `gh` the belt delivers, as a belt task meets it (#3409).

The belt's Python starts the `gh` PATH gives, where that is an install of
mise's (belt/pinned.py), so the version is whatever the task's environment
holds. Each row runs a repository's own file task
under a real mise, in a tree that includes the belt, and reads what
that task saw: the version `gh` answers with, and the variable that
turns its telemetry off.
"""

import subprocess
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import decoded, mise_config
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins


class Probe(Protocol):
    """The `probe` fixture: run one command line as a task's body."""

    def __call__(self, command: str) -> str:
        """Run `command` in a task and return what it printed."""
        ...


@pytest.fixture
def probe(tmp_path: Path, env: support.Env, store: standins.Store) -> Probe:
    """Give a row a repository whose one task is the command it names.

    Nothing is installed on the way: a tool the belt pins and the gate
    has not installed is a red row, never a download.

    Returns:
        The runner.

    """
    tree = tmp_path / "repo"
    tree.mkdir()
    (tree / "mise.toml").write_text(repo_support.delivered())

    def run(command: str) -> str:
        store.plant(
            tree / "mise-tasks" / "probe",
            f"#!/usr/bin/env bash\nset -euo pipefail\n{command}\n",
        )
        done = subprocess.run(
            ["mise", "run", "--quiet", "probe"],
            cwd=tree,
            env=repo_support.mise_env(
                tmp_path,
                env=env,
            ),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    return run


def test_the_belt_delivers_the_gh_it_pins(probe: Probe) -> None:
    """`gh --version` in a task answers with the version the config names."""
    pin = decoded.as_str(mise_config.belt_tools()["gh"], "the belt's gh pin")
    assert probe("gh --version").split()[:3] == ["gh", "version", pin]


def test_a_belt_task_runs_gh_with_telemetry_off(probe: Probe) -> None:
    """A task's environment holds the value gh reads as off."""
    assert probe('echo "${GH_TELEMETRY-unset}"') == "false\n"
