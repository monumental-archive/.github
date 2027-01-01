"""A repository built from scaffold/ survives the org's own gate (#777).

`lint:scaffold-assembly`'s logic (#2191). `scaffold/` is the entire
per-repo footprint of the governance stack: what every new repository
starts from at creation and every import at migration. This builds a
scratch repository from it, runs every `fix:*` task the belt names in
that repository, then every `lint:*` task, and is red when any of them
speaks. #758 is why: a repository built verbatim from the stubs
deadlocked its own fixer against its own checker while every canon
gate stayed green.

  a tree that tracks no scaffold/ is not the canon, and is skipped;
  every tracked file on disk under scaffold/ is a stub at the path it takes in
  a new repository, a trailing `.stub` stripped (#2189), unless
  DECLINED names it or it is a master fix:canon-files renders; a stub
  added to scaffold/ is assembled with no table to edit. BY_HAND are such
  masters and are assembled, with the gate stub, as a new repository copies
  them: mise starts no task of the belt's without them, that fixer
  included (#3598, #3860). So is each environment's mise config, which that
  fixer writes only where the repository tracks one;
  the probe's own files (`probe`) are added and the tree is tracked,
  then fix:canon-files writes the files the canon masters from the
  stub's `.github/canon.toml`, as a new repository does (#3442), and
  the tree is committed once: every belt linter reads the tracked files,
  and a later fixer's rewrite is meant to stay out of the index;
  the belt its mise configs include is THIS TREE'S (#3459): the canon's
  tracked files are committed to a second scratch repository (`served`),
  the gate stub pins that commit, and mise fetches it by the address the
  masters write, which git is told is that repository's. So a belt change
  in the branch is what is assembled, delivered as every repository's is
  (#3860), and each lock is the canon's. A config that pins no tool, as
  mise.linux.toml, has none (#3462). What mise fetched is in a cache of the
  scratch directory's, and a local config, which git does not track, opens
  that to a cached lint's sandbox, as the master opens mise's own;
  mise starts once to list the tasks, which is when it fetches the belt,
  then once for the fixers and once for the gate's tasks (#3545),
  offline, so neither it nor a fixer makes a request (#3753): the task's
  header names every environment of theirs, so their tools are installed
  before this runs. It starts in the scratch tree, with every inherited
  GIT_* scrubbed and the machine's git configuration unread, so the
  inner mise resolves its own lockfile, an inherited GIT_DIR cannot
  point a git at the calling repository, and a caller's excludes file
  cannot leave a stub out. The fixers take turns by their own `lock`,
  and the gate's tasks run side by side, as they do in a repository.
  Every task runs whatever another did, so one red cannot hide the rest;
  mise's report names each that failed, and each is a finding carrying
  the last twenty lines it said, written when the phase ends. What the
  run cannot go on past is a `findings.RefusedError`, written by the
  launcher (#2706).

Usage:
  belt scaffold-assembly

Run from the canon's top (the task's `dir`): it reads the tracked files
there. Exit 0 on an all-green run or a skip, 1 on a finding, 2 on a usage
error.
Stdlib only, and git and mise on PATH.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from belt import (
    canon_bump,
    canon_files,
    decoded,
    findings,
    gate_cache_key,
    gate_shard,
    identity,
    mise_config,
    mise_tasks,
    own_config,
    selections,
    tracked,
    tracked_copy,
    workflow_command,
)
from belt.skipped import skipped

SCAFFOLD = "scaffold/"
STUB = ".stub"
# The masters a new repository copies by hand, each to the path it has.
BY_HAND = frozenset({canon_files.SETTINGS, mise_config.ROOT_CONFIG})
# The gate stub, copied by hand too, and the version it is pinned at here: no
# release's, since the commit beside it is none's.
GATE = "ci.yml"
UNRELEASED = "v0.0.0"
# The assembled root config and each environment's (#3460).
CONFIGS = "mise*.toml"
# The line a cached lint's template lists what the sandbox opens under, in
# PLATFORM_CONFIG's master, and the config mise reads over that (#3462).
ALLOWED = "allow_read = [\n"
LOCAL = "mise.linux.local.toml"
# The fixer that writes the workflows, and the rest of what the canon
# masters, from the stubs' values.
WRITER = "fix:canon-files"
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
# The lines of a red task's output a finding carries.
SPOKE_LINES = 20
REPORT = """\
  added by the probe, not the scaffold: LICENSE, package.json, src/ts/ and
    src/mts/ (an index and a helper each), an empty node_modules/ — the
    repository declares no dependencies, so that is what installed means here
  added by the probe, not the scaffold: mise.lock and each mise.<env>.lock,
    the canon's own, as `mise lock` would write them for a repository that
    pins no tool beside the belt's
  added by the probe, not the scaffold: stryker.config.json and .coverage-floor
    (a repository shipping TypeScript adopts both, #1910)
  written by fix:canon-files, not copied: the masters it renders, but for
    those mise starts no task without, which it writes over: the mise
    settings, and mise.toml, each mise.<env>.toml and the gate stub, pinned
    at a commit of this tree; and the workflows the stub's .github/canon.toml
    names
  not exercised: .tsx and .cts — the scaffold's tsconfig declares no jsx, which
    a .tsx file needs (TS6142), and under verbatimModuleSyntax +
    erasableSyntaxOnly a .cts file can hold no module syntax at all (#868)
  not exercised: the Rust and Go legs — the belt pins no rust or go toolchain, so
    deny.toml is assembled as a file and their tasks skip clean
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
# The only GIT_* the scratch tree's git and every inner task are given.
# An inherited GIT_DIR, GIT_INDEX_FILE or GIT_WORK_TREE overrides the
# working directory, so the scratch tree's git would write into the
# CALLING repository, and GIT_CONFIG_PARAMETERS carries a caller's
# `git -c`: none is let through. Then every input git takes from the
# machine and not from the repository, each shut, so that what is
# assembled is the same everywhere:
#   the global and system configuration (git-config, FILES);
#   the per-user ignore file, core.excludesFile's default, which a null
#     global configuration leaves in play (gitignore);
#   the per-user attributes file, core.attributesFile's default, and the
#     system one (gitattributes);
#   the directory a new repository is copied from, hooks and
#     info/exclude with it: empty copies nothing (git-init, TEMPLATE
#     DIRECTORY).
# Last, who commits, the probe and any inner task alike: the identity
# the sign-off names.
GIT = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "core.excludesFile",
    "GIT_CONFIG_VALUE_0": os.devnull,
    "GIT_CONFIG_KEY_1": "core.attributesFile",
    "GIT_CONFIG_VALUE_1": os.devnull,
    "GIT_ATTR_NOSYSTEM": "1",
    "GIT_TEMPLATE_DIR": "",
    "GIT_AUTHOR_NAME": NAME,
    "GIT_AUTHOR_EMAIL": EMAIL,
    "GIT_COMMITTER_NAME": NAME,
    "GIT_COMMITTER_EMAIL": EMAIL,
}


def take(source: str, dest: Path) -> None:
    """Copy a tracked file of the canon, its mode kept, to `dest`.

    Raises:
        findings.RefusedError: it cannot be copied, as where it is gone from
            disk, which `served` leaves out, naming it.

    """
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, dest)
    except OSError as err:
        raise findings.RefusedError(
            f"could not be copied: {err.strerror}", subject=source
        ) from err


def probe(tree: Path) -> None:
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
      mise.lock and each environment's, with the trees beside them: the
        canon's, since the belt's tools are all the probe pins.
    """
    (tree / "node_modules").mkdir()
    take("LICENSE", tree / "LICENSE")
    locks = ("mise.lock", ":(glob)mise.*.lock", selections.LOCK_TREES)
    for locked in tracked.tracked(*locks):
        take(locked, tree / locked)
    written = {
        "package.json": PACKAGE_JSON,
        "stryker.config.json": "{}\n",
        ".coverage-floor": "90\n",
        **{f"src/{ext}/helper.{ext}": HELPER for ext in EXTENSIONS},
        **{f"src/{ext}/index.{ext}": INDEX for ext in EXTENSIONS},
    }
    for name, text in written.items():
        dest = tree / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)


def assemble(stubs: list[str], tree: Path, sha: str) -> int:
    """Copy each stub to its path in `tree`, but DECLINED's and most masters.

    One gone from disk is left out, as `served` leaves it out.
    The gate stub and each mise config pin the canon at `sha`, as whoever
    copies them writes it: to list one task, mise reads every environment's.

    Returns:
        How many were assembled, the gate stub aside.

    """
    rendered = {*canon_files.RENDERED, canon_files.STATEMENT}
    left = DECLINED.keys() | rendered - BY_HAND
    taken = [
        stub
        for stub in stubs
        if stub.removeprefix(SCAFFOLD) not in left and not tracked_copy.gone(stub)
    ]
    for stub in taken:
        take(stub, tree / stub.removeprefix(SCAFFOLD).removesuffix(STUB))
    canon = identity.repository()
    gate = tree / canon_files.WORKFLOWS / GATE
    take(f"{canon_files.TEMPLATES.name}/{GATE}", gate)
    gate.write_text(canon_bump.moved(decoded.text_file(gate), canon, UNRELEASED, sha))
    pin = f"{sha} # {UNRELEASED}"
    for config in tree.glob(CONFIGS):
        config.write_text(canon_files.at(decoded.text_file(config), pin))
    return len(taken)


def clean() -> dict[str, str]:
    """Name the environment every git and inner task gets.

    Returns:
        This process's environment, every GIT_* of its own out and
        the scratch tree's GIT in, and nothing that holds a mise to the
        gate's config (#3550): the scratch tree is a repository in a clone.
        Nor any GITHUB_* of the run this is in, which is another repository's:
        a task that read its event would judge the scratch tree as that pull
        request (#3906).
        Nor the environments this task's header names, which mise hands on
        in MISE_ENV: there, each task has its own alone (#3753).

    """
    own = own_config.own(os.environ)
    kept = {
        k: v
        for k, v in own.items()
        if k != "MISE_ENV" and not k.startswith(("GIT_", "GITHUB_"))
    }
    return kept | GIT


def git(tree: Path, *command: str) -> str:
    """Run a git command in `tree`, a repository of its own.

    Returns:
        What it printed, its line's end off.

    Raises:
        findings.RefusedError: it failed.

    """
    done = subprocess.run(
        ["git", *command], cwd=tree, env=clean(), stdout=subprocess.PIPE
    )
    if done.returncode:
        raise findings.RefusedError("the scratch repository could not be committed")
    return decoded.load_text(done.stdout).strip()


def served(canon: Path) -> str:
    """Commit the tracked files of the tree this stands in, at `canon`.

    A file git would ignore is one a repository may track, so none is left
    out but one gone from disk. A file that cannot be copied is
    `tracked_copy.copied`'s refusal, and a git that fails is `git`'s.

    Returns:
        The commit.

    """
    canon.mkdir()
    tracked_copy.copied(canon)
    git(canon, "init", "-q")
    git(canon, "add", "-A", "-f")
    git(canon, "commit", "-m", COMMIT)
    return git(canon, "rev-parse", "HEAD")


def fetching(canon: Path) -> dict[str, str]:
    """Name what has a mise fetch the canon from `canon`, and from nowhere else.

    git reads the address the masters write as that directory's, and mise's
    own two readers of git, which need not, are off.

    Returns:
        The variables, over GIT's.

    """
    given = int(GIT["GIT_CONFIG_COUNT"])
    return {
        "GIT_CONFIG_COUNT": str(given + 1),
        f"GIT_CONFIG_KEY_{given}": f"url.{canon.as_uri()}.insteadOf",
        f"GIT_CONFIG_VALUE_{given}": f"https://github.com/{identity.repository()}.git",
        "MISE_GIX": "false",
        "MISE_LIBGIT2": "false",
        "MISE_OFFLINE": "0",
    }


def opened(canon: Path, tree: Path) -> str:
    """Write the LOCAL of a repository whose belt is in `tree`.

    Returns:
        The master of PLATFORM_CONFIG in `canon`, whose list also holds that
        tree.

    """
    master = decoded.text_file(canon / SCAFFOLD / mise_config.PLATFORM_CONFIG)
    return master.replace(ALLOWED, f'{ALLOWED}  "{tree.as_posix()}",\n')


def written(inner: Inner, canon: Path) -> list[str]:
    """Track the assembled tree, have the canon's files written, and commit.

    LOCAL is written last, so git tracks no part of it.

    Returns:
        The tasks the belt names inside it.

    Raises:
        findings.RefusedError: a git step or the writer failed.

    """
    git(inner.tree, "init", "-b", "main")
    git(inner.tree, "add", "-A")
    names = inner.tasks(canon)
    if not inner.green([WRITER]):
        raise findings.RefusedError(f"{WRITER} failed on scaffold/.github/canon.toml")
    git(inner.tree, "add", "-A")
    git(inner.tree, "commit", "-m", COMMIT, "-m", SIGNOFF)
    (inner.tree / LOCAL).write_text(opened(Path.cwd(), inner.cache))
    return names


class Inner:
    """The assembled repository, run under this commit's belt."""

    def __init__(self, tree: Path, conf: Path) -> None:
        """Trust `tree` alone, and give mise `conf` for the machine's config.

        It is offline, and so is each task it starts (belt/offline.py): the
        gate reads no network, a fixer that runs in it included (#3753).
        mise colours the names it labels lines with on a runner, whatever
        it writes to, so its colour is off: a label is read by its text.
        """
        self.tree = tree
        self.ended = tree.with_name("ended.json")
        self.cache = tree.with_name("cache")
        self.env = clean() | {
            **gate_cache_key.OFFLINE,
            "MISE_CACHE_DIR": str(self.cache),
            "MISE_COLOR": "0",
            "MISE_CONFIG_DIR": str(conf),
            "MISE_TRUSTED_CONFIG_PATHS": str(tree),
        }

    def tasks(self, canon: Path) -> list[str]:
        """List the tasks the belt names inside the assembled repository.

        The first start of mise there, so the one that fetches the belt, from
        `canon`: every later one finds it in the cache.

        Returns:
            Every task name, hidden ones included, sorted.

        """
        return sorted(mise_tasks.tasks(cwd=self.tree, env=self.env | fetching(canon)))

    def failed(self) -> list[str]:
        """Read which tasks failed from the report mise wrote as the run ended.

        Returns:
            Each one's name, sorted.

        """
        ended = decoded.as_object(decoded.json_file(self.ended), "mise's report")
        ran = decoded.as_array(ended.get("tasks"), "mise's report's tasks")
        tasks = [decoded.as_object(task, "a task of mise's report") for task in ran]
        return sorted(
            decoded.as_str(task.get("name"), "a task's name in mise's report")
            for task in tasks
            if task.get("status") == "failed"
        )

    def green(self, tasks: list[str]) -> bool:
        """Run every task in one start of mise; each that fails is a finding.

        The finding carries the last SPOKE_LINES lines mise printed under
        the task's name, mise's warnings left out. The report is there,
        naming no task, before mise starts: one that ends without writing
        it is refused in its own words.

        nested-mise: running the assembled repository's OWN gate is what
        this check IS (#764, #777); the names come from the scratch tree,
        so there is no task to depend on. It runs inside the lint:*
        fan-out, the condition #82 raced under, and is safe there
        structurally: GIT_* scrubbed and the scratch tree holding its own
        lock, so the inner mise resolves that one. Keep both.

        Returns:
            Whether every task passed.

        Raises:
            findings.RefusedError: mise failed, and no task did.

        """
        self.ended.write_text('{"tasks": []}')
        asked = gate_shard.run_args(
            [[task] for task in tasks],
            "--continue-on-error",
            "--output=summary",
            f"--report-file={self.ended}",
        )
        done = subprocess.run(
            asked,
            cwd=self.tree,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if not done.returncode:
            return True
        lines = decoded.shown_text(done.stdout).rstrip().split("\n")
        failed = self.failed()
        if not failed:
            raise findings.RefusedError(
                f"'mise run' failed (exit {done.returncode}), and no task did:",
                lines[-SPOKE_LINES:],
            )
        for task in failed:
            label = f"[{task}] "
            said = [x.removeprefix(label) for x in lines if x.startswith(label)]
            kept = [x for x in said if not x.startswith("mise WARN")]
            detail = [f"  {line}" for line in kept[-SPOKE_LINES:]]
            findings.finding("", f"{task} spoke:", detail)
        return False


def report(count: int) -> None:
    """Say what was assembled and what this run does not exercise."""
    task = findings.task_name()
    workflow_command.say(f"{task}: {count} stub(s) assembled into a scratch repository")
    for stub, why in DECLINED.items():
        workflow_command.say(f"  not assembled: {stub} — {why}")
    # Before the inner tasks, which take minutes, so the report is read
    # while they run.
    workflow_command.say_lines(REPORT)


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

    A file of the canon, the writer, the commit, mise's listing or the
    gate that fails is refused where it fails, and the launcher writes it.

    Returns:
        0 on an all-green run or a skip; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt scaffold-assembly",
        description="A repository built from scaffold/ survives the org's own gate",
    ).parse_args(argv)
    stubs = tracked.tracked(SCAFFOLD)
    if not stubs:
        return skipped("no tracked scaffold/, not the canon")
    with tempfile.TemporaryDirectory() as scratch:
        tree, conf = Path(scratch, "repository"), Path(scratch, "conf")
        canon = Path(scratch, "canon")
        tree.mkdir()
        conf.mkdir()
        count = assemble(stubs, tree, served(canon))
        probe(tree)
        report(count)
        inner = Inner(tree, conf)
        fixers, gates = gate(inner, written(inner, canon))
    task = findings.task_name()
    workflow_command.say(
        f"{task}: {fixers} fixer(s) then {gates} gate task(s), all green"
    )
    return 0
