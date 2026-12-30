"""lint:scaffold-assembly's task file, over the canon's own scaffold/ (#777).

Each row runs the task's file as mise runs it, on links to the canon's
scaffold/, gate stub and LICENSE, beside a belt of the row's own: a fixer that
writes nothing and a few small tasks. The mise it starts is the real
one, so what the command asks of it, how mise labels what a task said
and the report it writes are mise's own (#3545), on a runner's terms:
`CI` is set, which has mise colour what it prints. The green row holds
that every stub the command declines is one the canon tracks. What the
command does is tests/unit/test_scaffold_assembly.py's (#2803). The
assembled repository's own gate is the real task's business in the
canon's gate, not these rows'.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import canon_files, mise_config, scaffold_assembly, selections
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

TASK = "lint:scaffold-assembly"
OPENING = "#!/usr/bin/env bash\nset -euo pipefail\n"
# Each planted task adds its name to the file `ran` beside the canon.
RAN = 'echo "${MISE_TASK_NAME:?}" >> "${RAN:?}"\n'


class Assembled(Protocol):
    """The `assembled` fixture: run the task beside a belt of these tasks."""

    def __call__(self, **tasks: str) -> subprocess.CompletedProcess[str]:
        """Plant each task, `<group>_<name>` to its shell, and run the lint."""
        ...


@pytest.fixture
def scaffold(tmp_path: Path, plant: repo_support.Plant) -> Path:
    """Plant the canon's own scaffold and what it is assembled with.

    The belt's includes are there and pin no tool.

    Returns:
        The tree's top.

    """
    names = repo_support.tracked(
        repo_support.CANON,
        "scaffold/",
        "workflow-templates/ci.yml",
        "LICENSE",
        "mise.lock",
        selections.LOCK_TREES,
    )
    includes = repo_support.tracked(repo_support.CANON, "mise/include/")
    return plant(tmp_path / "canon", names, dict.fromkeys(includes, ""))


@pytest.fixture
def assembled(
    scaffold: Path,
    track: support.Track,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    store: standins.Store,
) -> Assembled:
    """Give a row the task, run in that tree beside a belt of the row's.

    Returns:
        The runner.

    """

    def run(**tasks: str) -> subprocess.CompletedProcess[str]:
        for name, shell in {"fix_canon-files": "", **tasks}.items():
            file = scaffold / "mise/tasks" / name.replace("_", "/")
            store.plant(file, f"{OPENING}{RAN}{shell}")
        track(scaffold)
        as_mise = task_run(TASK)
        base = scaffold.parent
        # The caller is online, so an offline switch a task meets is the lint's.
        given = repo_support.mise_env(
            base,
            env=env,
            CI="true",
            MISE_OFFLINE="0",
            ORG_FINDINGS="",
            RAN=str(base / "ran"),
        )
        return subprocess.run(
            as_mise.argv,
            cwd=scaffold,
            env=given | as_mise.env,
            capture_output=True,
            text=True,
        )

    return run


def test_the_task_assembles_the_canons_own_scaffold(
    assembled: Assembled, scaffold: Path
) -> None:
    """The file runs the command: every stub but the declined, all green."""
    done = assembled(fix_one="", lint_one="")
    assert (done.returncode, done.stderr) == (0, "")
    said = done.stdout.splitlines()
    stubs = repo_support.tracked(repo_support.CANON, "scaffold/")
    # The security statement's master is one more, and those copied by hand,
    # which are assembled, so many less.
    masters = len(canon_files.RENDERED) + 1 - len(scaffold_assembly.BY_HAND)
    count = len(stubs) - len(scaffold_assembly.DECLINED) - masters
    assert (said[0], said[-1]) == (
        f"{TASK}: {count} stub(s) assembled into a scratch repository",
        f"{TASK}: 2 fixer(s) then 1 gate task(s), all green",
    )
    # The writer is a fixer too, and runs again among them.
    first, *fixers, last = (scaffold.parent / "ran").read_text().splitlines()
    assert (first, sorted(fixers), last) == (
        "fix:canon-files",
        ["fix:canon-files", "fix:one"],
        "lint:one",
    )


def test_the_header_names_every_environment_the_assembly_starts() -> None:
    """Each is installed before the inner mise, which can fetch none (#3753)."""
    tasks = mise_config.belt_tasks()
    held = {name: {*mise_config.environments(task)} for name, task in tasks.items()}
    header = held.pop(TASK)
    started = (held[name] for name in held if name.startswith(("fix:", "lint:")))
    assert header == set().union(*started)


def test_every_task_of_the_assembly_is_told_it_is_offline(
    assembled: Assembled, scaffold: Path
) -> None:
    """The switch mise reads reaches a fixer and a gate task alike (#3753)."""
    told = 'echo "${MISE_OFFLINE-unset}" >> "${RAN:?}.offline"\n'
    done = assembled(fix_one=told, lint_one=told)
    assert (done.returncode, done.stderr) == (0, "")
    assert (scaffold.parent / "ran.offline").read_text().split() == ["1", "1"]


def test_each_red_task_is_a_finding_with_what_it_said(
    assembled: Assembled, scaffold: Path
) -> None:
    """Two red at once and a green one: each red named, with its own lines alone."""
    done = assembled(
        lint_green="echo fine\n",
        lint_loud='for i in {1..30}; do echo "loud ${i}"; done\nexit 3\n',
        lint_odd="printf 'odd \\xff\\n'\necho '[lint:loud] not its own' >&2\nexit 1\n",
    )
    assert done.returncode == 1
    heads = [f"{TASK}: lint:loud spoke:", f"{TASK}: lint:odd spoke:"]
    lines = done.stderr.splitlines()
    assert [line for line in lines if line.endswith("spoke:")] == heads
    loud, odd = (lines.index(head) for head in heads)
    end = lines.index(f"{TASK}: a repository built from scaffold/ fails the org's gate")
    # Of the two, mise says once more that a task failed under the first.
    closing = "    ERROR task failed"
    said = [line for line in lines[loud + 1 : odd] if line != closing]
    assert len(lines[loud + 1 : odd]) == scaffold_assembly.SPOKE_LINES
    assert said[-2:] == ["    loud 30", "    exited with status 3"]
    assert [line for line in lines[odd + 2 : end] if line != closing] == [
        "    odd \ufffd",
        "    [lint:loud] not its own",
        "    exited with status 1",
    ]
    assert sorted((scaffold.parent / "ran").read_text().splitlines()[-3:]) == [
        "lint:green",
        "lint:loud",
        "lint:odd",
    ]
