"""A repository built from scaffold/ survives the org's own gate (#777).

`lint:scaffold-assembly`'s logic (#2191). `scaffold/` is the entire
per-repo footprint of the governance stack: what every new repository
copies at creation and every import copies at migration. This builds a
scratch repository from it, runs every `fix:*` task the belt names in
that repository, then every `lint:*` task, and is red when any of them
speaks. #758 is why: a repository built verbatim from the stubs
deadlocked its own fixer against its own checker while every canon
gate stayed green.

  a tree that tracks no scaffold/ is not the canon, and is skipped;
  every tracked file under scaffold/ is a stub at the path it takes in
  a new repository, a trailing `.stub` stripped (#2189), unless
  DECLINED names it; a stub added to scaffold/ is assembled with no
  table to edit;
  the probe's own files (`probe`) are added, then the tree is committed
  once: every belt linter reads the tracked files, and a fixer's
  rewrite is meant to stay out of the index;
  each task runs as `mise run <task>` in the scratch tree, with the
  belt pinned to THIS COMMIT'S `mise/config.toml`
  (MISE_GLOBAL_CONFIG_FILE) and every GIT_* override scrubbed, so the
  inner mise resolves its own lockfile and an inherited GIT_DIR cannot
  point a git at the calling repository. Every task runs and the
  failures are collected, so one red cannot hide the rest; a task that
  spoke is a finding carrying the last twenty lines it said, written
  as it ends. Every red is a `findings.RefusedError`, written by the
  launcher (#2706).

Usage:
  belt scaffold-assembly

Run from the canon's top (the task's `dir`): it reads scaffold/,
LICENSE, workflow-templates/ci.yml and mise/config.toml there. Exit 0
on an all-green run or a skip, 1 on a finding, 2 on a usage error.
Stdlib only, and git and mise on PATH.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from belt import findings, mise_tasks, tracked
from belt.skipped import skipped

SCAFFOLD = "scaffold/"
STUB = ".stub"
# The belt under test is this commit's, not the one the machine wears:
# ORG_BELT_DIR resolves through the clone's link to the gate stub's pin,
# so a belt change in the branch would be assembled against the pinned
# belt and prove nothing about the pull request.
BELT = "mise/config.toml"
# stub: why not. Printed with the run: a stub this check does not
# exercise is a stub it does not speak for.
DECLINED = {
    "README.md": "the directory's own documentation, not a file a repo copies",
    "README-badges.md": "the badge catalogue fix:badges reads from the canon",
    "REUSE.toml.stub": (
        "its holes are the licence identity only the repo can choose (#214)"
    ),
    "CITATION.cff": (
        "fix:citation renders it from REUSE.toml; a copy would be hand-filled"
    ),
}
# GIT_DIR, GIT_INDEX_FILE and GIT_WORK_TREE override the working
# directory, so an inherited one would make the scratch tree's git write
# into the CALLING repository. Scrubbed for every git and every inner
# task, not assumed absent.
SCRUBBED = frozenset({
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_WORK_TREE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_COMMON_DIR",
})
# The lines of a red task's output a finding carries.
SPOKE_LINES = 20
REPORT = """\
  added by the probe, not the scaffold: LICENSE, package.json, src/ts/ and
    src/mts/ (an index and a helper each), an empty node_modules/ — the
    repository declares no dependencies, so that is what installed means here
  added by the probe, not the scaffold: stryker.config.json and .coverage-floor
    (a repository shipping TypeScript adopts both, #1910) and .github/workflows/ci.yml
    (workflow-templates/ci.yml verbatim, the gate stub a new repository copies)
  not exercised: .tsx and .cts — the scaffold's tsconfig declares no jsx, which
    a .tsx file needs (TS6142), and under verbatimModuleSyntax +
    erasableSyntaxOnly a .cts file can hold no module syntax at all (#868)
  not exercised: the Rust and Go legs — the belt pins no rust or go toolchain, so
    deny.toml and .golangci.yml are assembled as files and their tasks skip clean
  not exercised: ci's test/build collection — the stub mise-tasks/test is a failing
    TODO test on purpose, so this runs the lint:* layer the same collection gathers
"""
PACKAGE_JSON = """\
{
  "name": "scaffold-probe",
  "private": true,
  "type": "module",
  "engines": {
    "node": ">=24"
  }
}
"""
HELPER = """\
export function helped(): string {
  return "probe";
}
"""
INDEX = """\
import { helped } from "./helper";

export function main(): string {
  return helped();
}
"""
EXTENSIONS = ("ts", "mts")
COMMIT = "chore: assemble a repository from the scaffold"
NAME = "scaffold probe"
EMAIL = "probe@invalid"
SIGNOFF = f"Signed-off-by: {NAME} <{EMAIL}>"
# Who commits in the scratch tree, the probe and any inner task alike:
# the identity its sign-off names, whatever git identity the caller has.
IDENTITY = {
    "GIT_AUTHOR_NAME": NAME,
    "GIT_AUTHOR_EMAIL": EMAIL,
    "GIT_COMMITTER_NAME": NAME,
    "GIT_COMMITTER_EMAIL": EMAIL,
}


def probe(tree: Path, canon: Path) -> None:
    """Add the probe's own files, which are NOT the scaffold, to `tree`.

    The smallest repository the stubs describe. Kept minimal and listed
    in the report, because anything added here can draw findings of its
    own: a hand-written package.json did exactly that while the task was
    being built.

      LICENSE: lint:licence asks only that the choice was MADE, and the
        choice is the one thing a stub cannot make (#214); the canon's
        own 0BSD text stands in for one.
      package.json: `"type": "module"`, without which nodenext reads a
        .ts file as CommonJS and verbatimModuleSyntax refuses its export
        (TS1287). No dependencies, so the empty node_modules is what
        "installed" means here: lint:types otherwise refuses a tracked
        package.json whose dependencies are absent.
      src/<ext>/: one extensionless relative import per TypeScript
        source extension, #758's shape and the one line that makes the
        fixer/checker pair speak. TWO extensions, because #868 was `.js`
        being right for one and wrong for the other. Each pair gets its
        own directory: with helper.ts and helper.mts side by side,
        `./helper` is ambiguous and tsc names the wrong counterpart.
      stryker.config.json, .coverage-floor: a repository that ships
        TypeScript tracks its mutation file and a floor
        (lint:test-adoption, #1910), and src/ makes the probe one. No
        lint:* or fix:* reads what they hold, so each is the smallest
        file there is.
      .github/workflows/ci.yml: workflow-templates/ci.yml verbatim, the
        gate stub a new repository copies, so the probe gates what one
        gets.
    """
    (tree / "node_modules").mkdir()
    copied = {
        "LICENSE": canon / "LICENSE",
        ".github/workflows/ci.yml": canon / "workflow-templates/ci.yml",
    }
    written = {
        "package.json": PACKAGE_JSON,
        "stryker.config.json": "{}\n",
        ".coverage-floor": "90\n",
        **{f"src/{ext}/helper.{ext}": HELPER for ext in EXTENSIONS},
        **{f"src/{ext}/index.{ext}": INDEX for ext in EXTENSIONS},
    }
    files = {name: source.read_bytes() for name, source in copied.items()}
    files |= {name: text.encode() for name, text in written.items()}
    for name, data in files.items():
        dest = tree / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


def assemble(stubs: list[str], tree: Path) -> int:
    """Copy each stub DECLINED does not name to its path in `tree`.

    Returns:
        How many were assembled.

    Raises:
        findings.RefusedError: a tracked stub cannot be read.

    """
    count = 0
    for each in stubs:
        stub = each.removeprefix(SCAFFOLD)
        if stub in DECLINED:
            continue
        dest = tree / stub.removesuffix(STUB)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy(each, dest)
        except OSError as err:
            raise findings.RefusedError(
                f"{each} is tracked but unreadable here"
            ) from err
        count += 1
    return count


def clean() -> dict[str, str]:
    """Name the environment every git and inner task gets.

    Returns:
        This process's environment, every GIT_* override in SCRUBBED out
        and the probe's IDENTITY in.

    """
    return {k: v for k, v in os.environ.items() if k not in SCRUBBED} | IDENTITY


def commit(tree: Path) -> None:
    """Commit `tree` once, as a repository of its own.

    Raises:
        findings.RefusedError: a git step failed.

    """
    env = clean()
    for argv in (
        ["git", "init", "-q", "-b", "main"],
        ["git", "add", "-A"],
        ["git", "commit", "-q", "--no-gpg-sign", "-m", COMMIT, "-m", SIGNOFF],
    ):
        if subprocess.run(argv, cwd=tree, env=env).returncode:
            raise findings.RefusedError("the scratch repository could not be committed")


class Inner:
    """The assembled repository, run under this commit's belt."""

    def __init__(self, tree: Path, belt: Path) -> None:
        """Pin the inner mise to `belt`, trusting only `tree`."""
        self.tree = tree
        self.env = clean() | {
            "MISE_GLOBAL_CONFIG_FILE": str(belt),
            "MISE_TRUSTED_CONFIG_PATHS": str(tree),
        }

    def tasks(self) -> list[str]:
        """List the tasks the belt names inside the assembled repository.

        Returns:
            Every task name, hidden ones included, sorted.

        """
        return sorted(mise_tasks.tasks(cwd=self.tree, env=self.env))

    def run(self, task: str) -> None:
        """Run one task in the assembled repository.

        nested-mise: running the assembled repository's OWN gate is what
        this check IS (#764, #777); the names come from the scratch tree,
        so there is no task to depend on. It runs inside the lint:*
        fan-out, the condition #82 raced under, and is safe there
        structurally: GIT_* scrubbed and the belt pinned, so the inner
        mise resolves its own lockfile in the scratch tree. Keep both.

        Raises:
            findings.RefusedError: it failed; the finding carries the
                last SPOKE_LINES lines it said, mise's warnings left out.

        """
        done = subprocess.run(
            ["mise", "run", task],
            cwd=self.tree,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if not done.returncode:
            return
        lines = done.stdout.decode(errors="replace").splitlines()
        said = [x for x in lines if not x.startswith("mise WARN")]
        detail = [f"  {line}" for line in said[-SPOKE_LINES:]]
        raise findings.RefusedError(f"{task} spoke:", detail)

    def green(self, tasks: list[str]) -> bool:
        """Run every task, writing each that spoke as it ends.

        One red cannot hide the rest, and a task that spoke is said
        while the next one runs.

        Returns:
            Whether every task passed.

        """
        passed = True
        for task in tasks:
            try:
                self.run(task)
            except findings.RefusedError as spoke:
                spoke.write()
                passed = False
        return passed


def report(count: int) -> None:
    """Say what was assembled and what this run does not exercise."""
    task = findings.task_name()
    print(f"{task}: {count} stub(s) assembled into a scratch repository")
    for stub, why in DECLINED.items():
        print(f"  not assembled: {stub} — {why}")
    # Before the inner tasks, which take minutes, so the report is read
    # while they run.
    print(REPORT, end="", flush=True)


def gate(inner: Inner, names: list[str]) -> tuple[int, int]:
    """Run the fixers, then the gate tasks, collecting every red.

    Returns:
        How many fixers and gate tasks ran, all green.

    Raises:
        findings.RefusedError: the belt named no fixer or no gate task,
            or one spoke.

    """
    fixers = [name for name in names if name.startswith("fix:")]
    gates = [name for name in names if name.startswith("lint:")]
    # A run that enumerated nothing and reported success would be this
    # check announcing that it checked nothing: the belt has both.
    if not fixers:
        raise findings.RefusedError(
            "the belt named no fix:* tasks inside the assembled repo"
        )
    if not inner.green(fixers):
        raise findings.RefusedError(
            "a fixer failed on a repository built from scaffold/"
        )
    if not gates:
        raise findings.RefusedError(
            "the belt named no lint:* tasks inside the assembled repo"
        )
    if not inner.green(gates):
        raise findings.RefusedError(
            "a repository built from scaffold/ fails the org's gate",
            [
                (
                    "the task above is what spoke — a red is a defect in"
                    " scaffold/ only if the task"
                ),
                "is judging a stub; read what it said before changing anything",
            ],
        )
    return len(fixers), len(gates)


def main(argv: list[str]) -> int:
    """Assemble scaffold/ into a scratch repository and run its gate.

    Returns:
        0 on an all-green run or a skip; argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: a stub, the commit, mise's listing or an
            inner task failed.

    """
    argparse.ArgumentParser(
        prog="belt scaffold-assembly",
        description="A repository built from scaffold/ survives the org's own gate",
    ).parse_args(argv)
    stubs = tracked.tracked(SCAFFOLD)
    if not stubs:
        return skipped("no tracked scaffold/, not the canon")
    task = findings.task_name()
    canon = Path.cwd()
    with tempfile.TemporaryDirectory() as scratch:
        tree = Path(scratch)
        count = assemble(stubs, tree)
        probe(tree, canon)
        commit(tree)
        report(count)
        inner = Inner(tree, canon / BELT)
        try:
            names = inner.tasks()
        except mise_tasks.MiseUnanswerableError as err:
            raise findings.RefusedError(str(err)) from err
        fixers, gates = gate(inner, names)
    print(f"{task}: {fixers} fixer(s) then {gates} gate task(s), all green")
    return 0
