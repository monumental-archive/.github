"""A repository built from scaffold/ survives the org's own gate (#777).

`lint:scaffold-assembly`'s logic (#2191). `scaffold/` is the entire
per-repo footprint of the governance stack: what every new repository
copies at creation and every import copies at migration. This builds a
scratch repository from it, runs every `fix:*` task the belt names in
that repository, then every `lint:*` task, and is red when any of them
speaks. #758 is why: a repository built verbatim from the stubs
deadlocked its own fixer against its own checker while every canon
gate stayed green.

  the task's file skips a tree that tracks no scaffold/ (not the
  canon) before it starts this;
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
  spoke is a finding carrying the last twenty lines it said.

Usage:
  belt scaffold-assembly

Run from the canon's top (the task's `dir`): it reads scaffold/,
LICENSE, workflow-templates/ci.yml and mise/config.toml there. Exit 0
on an all-green run, 1 on a finding, 2 on a usage error.
Stdlib only, and git and mise on PATH.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from belt import decoded, findings, tracked

EXIT_RED = 1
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
  "type": "module"
}
"""
HELPER = 'export const helped = (): string => "probe";\n'
INDEX = """\
import { helped } from "./helper";

export const main = (): string => helped();
"""
COMMIT = "chore: assemble a repository from the scaffold"
SIGNOFF = "Signed-off-by: scaffold probe <probe@invalid>"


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
    (tree / "node_modules").mkdir(parents=True, exist_ok=True)
    (tree / ".github/workflows").mkdir(parents=True, exist_ok=True)
    shutil.copy(canon / "LICENSE", tree / "LICENSE")
    shutil.copy(canon / "workflow-templates/ci.yml", tree / ".github/workflows/ci.yml")
    (tree / "package.json").write_text(PACKAGE_JSON, encoding="utf-8")
    (tree / "stryker.config.json").write_text("{}\n", encoding="utf-8")
    (tree / ".coverage-floor").write_text("90\n", encoding="utf-8")
    for ext in ("ts", "mts"):
        src = tree / "src" / ext
        src.mkdir(parents=True, exist_ok=True)
        (src / f"helper.{ext}").write_text(HELPER, encoding="utf-8")
        (src / f"index.{ext}").write_text(INDEX, encoding="utf-8")


def assemble(stubs: list[str], tree: Path) -> int | None:
    """Copy each stub DECLINED does not name to its path in `tree`.

    Returns:
        How many were assembled; None, after the finding, when a tracked
        stub cannot be read.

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
        except OSError:
            findings.finding("", f"{each} is tracked but unreadable here")
            return None
        count += 1
    return count


def clean() -> dict[str, str]:
    """Name the environment every git and inner task gets.

    Returns:
        This process's environment, every GIT_* override in SCRUBBED out.

    """
    return {k: v for k, v in os.environ.items() if k not in SCRUBBED}


def commit(tree: Path) -> bool:
    """Commit `tree` once, as a repository of its own.

    Returns:
        Whether it was committed; False after the finding.

    """
    steps: tuple[tuple[str, ...], ...] = (
        ("init", "-q", "-b", "main"),
        ("config", "user.name", "scaffold probe"),
        ("config", "user.email", "probe@invalid"),
        ("config", "commit.gpgsign", "false"),
        ("add", "-A"),
        ("commit", "-q", "-m", COMMIT, "-m", SIGNOFF),
    )
    env = clean()
    for step in steps:
        if subprocess.run(
            [tracked.GIT, *step], cwd=tree, env=env, check=False
        ).returncode:
            findings.finding("", "the scratch repository could not be committed")
            return False
    return True


class Inner:
    """The assembled repository, run under this commit's belt."""

    def __init__(self, tree: Path, belt: Path) -> None:
        """Pin the inner mise to `belt`, trusting only `tree`."""
        self.tree = tree
        self.mise = shutil.which("mise") or "mise"
        self.env = clean() | {
            "MISE_GLOBAL_CONFIG_FILE": str(belt),
            "MISE_TRUSTED_CONFIG_PATHS": str(tree),
        }

    def tasks(self) -> list[str]:
        """List the tasks the belt names inside the assembled repository.

        Returns:
            Every task name, sorted; none when mise cannot list them.

        """
        done = subprocess.run(
            [self.mise, "tasks", "ls", "--json"],
            cwd=self.tree,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
        )
        if done.returncode:
            return []
        listed = decoded.as_array(decoded.load_json(done.stdout), "mise tasks ls")
        return sorted(
            decoded.as_str(decoded.as_object(entry, "a task")["name"], "a task's name")
            for entry in listed
        )

    def run(self, task: str) -> bool:
        """Run one task in the assembled repository.

        nested-mise: running the assembled repository's OWN gate is what
        this check IS (#764, #777); the names come from the scratch tree,
        so there is no task to depend on. It runs inside the lint:*
        fan-out, the condition #82 raced under, and is safe there
        structurally: GIT_* scrubbed and the belt pinned, so the inner
        mise resolves its own lockfile in the scratch tree. Keep both.

        Returns:
            Whether it passed; False after the finding, which carries the
            last SPOKE_LINES lines it said, mise's warnings left out.

        """
        done = subprocess.run(
            [self.mise, "run", task],
            cwd=self.tree,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            check=False,
        )
        if not done.returncode:
            return True
        said = [x for x in done.stdout.splitlines() if not x.startswith("mise WARN")]
        detail = [f"  {line}" for line in said[-SPOKE_LINES:]]
        findings.finding("", f"{task} spoke:", detail)
        return False


def report(count: int) -> None:
    """Say what was assembled and what this run does not exercise."""
    task = findings.task_name()
    print(f"{task}: {count} stub(s) assembled into a scratch repository", flush=True)
    for stub, why in DECLINED.items():
        print(f"  not assembled: {stub} — {why}", flush=True)
    print(REPORT, end="", flush=True)


def gate(inner: Inner, names: list[str]) -> int | None:
    """Run the fixers, then the gate tasks, collecting every red.

    Returns:
        How many gate tasks ran, all green; None after the finding.

    """
    fixers = [name for name in names if name.startswith("fix:")]
    gates = [name for name in names if name.startswith("lint:")]
    # A run that enumerated nothing and reported success would be this
    # check announcing that it checked nothing: the belt has both.
    if not fixers:
        findings.finding("", "the belt named no fix:* tasks inside the assembled repo")
        return None
    fixed = [inner.run(task) for task in fixers]
    if not all(fixed):
        findings.finding("", "a fixer failed on a repository built from scaffold/")
        return None
    if not gates:
        findings.finding("", "the belt named no lint:* tasks inside the assembled repo")
        return None
    gated = [inner.run(task) for task in gates]
    if not all(gated):
        findings.finding(
            "",
            "a repository built from scaffold/ fails the org's gate",
            [
                (
                    "the task above is what spoke — a red is a defect in"
                    " scaffold/ only if the task"
                ),
                "is judging a stub; read what it said before changing anything",
            ],
        )
        return None
    return len(gates)


def main(argv: list[str]) -> int:
    """Assemble scaffold/ into a scratch repository and run its gate.

    Returns:
        0 on an all-green run, EXIT_RED on a finding;
        argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt scaffold-assembly",
        description="A repository built from scaffold/ survives the org's own gate",
    ).parse_args(argv)
    task = findings.task_name()
    stubs = tracked.tracked(SCAFFOLD)
    canon = Path.cwd()
    with tempfile.TemporaryDirectory() as scratch:
        tree = Path(scratch)
        count = assemble(stubs, tree)
        if count is None:
            return EXIT_RED
        probe(tree, canon)
        if not commit(tree):
            return EXIT_RED
        report(count)
        inner = Inner(tree, canon / BELT)
        names = inner.tasks()
        fixers = sum(name.startswith("fix:") for name in names)
        gates = gate(inner, names)
        if gates is None:
            return EXIT_RED
    print(f"{task}: {fixers} fixer(s) then {gates} gate task(s), all green", flush=True)
    return 0
