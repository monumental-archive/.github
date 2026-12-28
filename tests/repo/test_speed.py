"""`audit:speed` end to end, on a scratch repository with one release (#3296).

The task's own file, a real mise, a real clock and, on Linux, a real scope
for each server (belt/session.py). What the verdict is at each figure is
tests/unit/test_speed.py's, whose clock is its own: here one row reads that
both kinds of case are timed on both trees, and one that a tree far slower
than its release is red. On Linux the belt's Valgrind counts the command in
both, and a row of its own reads that a count repeats (#3313).
"""

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, speed, workflow_yaml
from tests.repo import support as repo_support
from tests.support import sessions
from tests.support import shared as support

if TYPE_CHECKING:
    from tests.support import standins

TASK = "audit:speed"
# `built/` is untracked: only the build puts a program there.
PLAN = """build = [
  "sh", "-c",
  "mkdir built && cp program server built && echo $BUILT_BY$ADDED$BELTS > built/by",
]

[serve]
run = ["built/server", "{address}", "site"]

[[case]]
name = "a command"
run = ["built/program"]
stdin = "input"

[[case]]
name = "a request"
get = "/page.html"
"""
# What each tree's own `mise.toml` gives its build. This tree's has gained a
# variable. A clone's belt sets another, in a file under the top that git does
# not track. A task, this one included, is started with both.
PINS = '[env]\nBUILT_BY = "{by}"\n'
# A program whose time is the work it does. It refuses any input but this
# tree's, and a build that another tree's mise ran. It starts no process: the
# count of a shell that does can move by an instruction on a busy machine, and
# a count that does not repeat is not judged (#3313).
PROGRAM = """#!/bin/sh
read -r given
left={work}
while [ "${{left}}" -gt 0 ]; do left=$((left - 1)); done
read -r built < "${{0%/*}}/by"
[ "${{given}}" = "today's" ] && [ "${{built}}" = "{by}" ]
"""
SERVER = """#!/bin/sh
exec "${ORG_PYTHON}" -m http.server "${1##*:}" --bind "${1%:*}" --directory "$2"
"""
FEW, MANY = 1000, 100000


@dataclass
class Scratch:
    """A repository of a release and one commit more, and its environment."""

    top: Path
    env: dict[str, str]
    store: standins.Store

    def commit(self, files: dict[str, str]) -> None:
        """Commit the files, the ones with a `#!` line as programs."""
        for name, text in files.items():
            path = self.top / name
            path.parent.mkdir(exist_ok=True)
            if text.startswith("#!"):
                self.store.plant(path, text)
            else:
                path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--no-gpg-sign", "-m", "planted")

    def git(self, *args: str) -> None:
        """Run git in the repository."""
        subprocess.run(["git", *args], cwd=self.top, env=self.env, check=True)


@pytest.fixture
def scratch(tmp_path: Path, env: support.Env, store: standins.Store) -> Scratch:
    """Plant the release v0.1.0, whose own `site` and `input` are stale.

    Returns:
        The repository, its programs' environment holding no belt.

    """
    top = tmp_path / "repo"
    top.mkdir()
    nothing = tmp_path / "nothing"
    nothing.mkdir()
    planted = Scratch(
        top,
        env(
            MISE_CONFIG_DIR=str(nothing),
            MISE_GLOBAL_CONFIG_FILE=str(nothing / "config.toml"),
            MISE_TRUSTED_CONFIG_PATHS=str(top),
            ADDED="-added",
            BELTS="-belts",
            **sessions.reachable(),
        ),
        store,
    )
    planted.git("init", "-q")
    planted.commit({
        "speed.toml": PLAN,
        "mise.toml": PINS.format(by="release"),
        "program": PROGRAM.format(work=FEW, by="release-belts"),
        "server": SERVER,
        "input": "the release's\n",
    })
    planted.git("tag", "--no-sign", "v0.1.0")
    return planted


def tree(work: int) -> dict[str, str]:
    """Write the commit after the release, its program doing so much work.

    Returns:
        Each file to its text.

    """
    return {
        "mise.toml": f'{PINS.format(by="tree")}ADDED = "-added"\n',
        "program": PROGRAM.format(work=work, by="tree-added-belts"),
        "input": "today's\n",
        "site/page.html": "a page\n",
    }


def timed(
    scratch: Scratch, task_run: repo_support.TaskRunner
) -> subprocess.CompletedProcess[str]:
    """Run the task in the repository, beside a clone's untracked belt config.

    Returns:
        The finished run.

    """
    belt = scratch.top / ".config" / "mise" / "conf.d" / "belt.toml"
    belt.parent.mkdir(parents=True)
    belt.write_text('[env]\nBELTS = "-belts"\n')
    run = task_run(TASK)
    return subprocess.run(
        run.argv,
        cwd=scratch.top,
        env=scratch.env | run.env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )


def ratios(out: str) -> dict[str, float]:
    """Read each compared case's line.

    Returns:
        The case to its ratio.

    """
    line = re.compile(
        rf"^{TASK}: (.+): [\d.]+ ms in this tree, [\d.]+ ms in v0\.1\.0,"
        r" x([\d.]+)(?:;.*)?$",
        re.MULTILINE,
    )
    return {str(case): float(ratio) for case, ratio in line.findall(out)}


def test_a_release_and_a_tree_are_timed_on_a_command_and_a_request(
    scratch: Scratch, task_run: repo_support.TaskRunner
) -> None:
    """Exported, built each by its own mise and served, on today's inputs.

    The release tracks no page and another input, so it answers only where
    it is given this tree's. How far two equal programs come out apart is
    the machine's, so the row reads that they were compared and no figure.
    """
    scratch.commit(tree(FEW))
    done = timed(scratch, task_run)
    assert set(ratios(done.stdout)) == {"a command", "a request"}, done


def test_a_tree_whose_program_does_more_work_is_red(
    scratch: Scratch, task_run: repo_support.TaskRunner
) -> None:
    """A hundred times the work: the finding names the case and the release."""
    scratch.commit(tree(MANY))
    done = timed(scratch, task_run)
    assert done.returncode == 1, done
    assert ratios(done.stdout)["a command"] > 1.25
    found = re.compile(
        rf"^{TASK}: a command: takes [\d.]+ ms, more than 1\.25 times the"
        r" [\d.]+ ms it took in v0\.1\.0$",
        re.MULTILINE,
    )
    assert found.search(done.stderr), done.stderr
    counted = f"{TASK}: a command: executes "
    assert (counted in done.stderr) == (sys.platform == "linux"), done.stdout


@pytest.mark.skipif(sys.platform != "linux", reason="the belt's Valgrind is Linux's")
def test_the_belts_valgrind_gives_a_program_one_count() -> None:
    """Counted twice as the command counts a case: one number, and not none."""
    program = Path(support.tool("true"))
    case = speed.Command("a program", [program.name], os.devnull)
    tree = speed.Tree("this tree", program.parent, 0, Path(os.devnull))
    first, second = speed.counts(case, tree, [], support.tool("valgrind"))
    assert first == second
    assert first > 0


@pytest.mark.parametrize("job", ["applies", "speed"])
def test_a_job_that_asks_for_the_release_fetches_every_tag(job: str) -> None:
    """With no history the command finds no release, and would skip."""
    workflow = repo_support.CANON / ".github" / "workflows" / "repo-deep-tests.yml"
    jobs = workflow_yaml.jobs(workflow_yaml.document(workflow))
    (checkout,) = [
        decoded.as_object(step["with"], "with")
        for step in workflow_yaml.steps(jobs[job])
        if str(step.get("uses", "")).startswith("actions/checkout@")
    ]
    assert checkout["fetch-depth"] == 0
