"""Type-check a repository's TypeScript at the org's level (#445).

`lint:types`, moved from its task body with #2191. Every project
(belt/tsconfig.py's selection) is checked with `tsc -p`, every dial in
`mise/tsc-flags.txt` forced on the command line, where a flag beats
the same key in the project's own config. Then every tracked
TypeScript file must be one a project checked.

Every check that can run, runs, and the run is red once:

- TypeScript tracked and no project: tsc refuses a file list when a
  project exists, so a project is how the org checks.
- tsc missing from the belt.
- `@ts-nocheck` anywhere. The suppression ladder is clippy's exactly.
  `@ts-expect-error` is the only survivor: it self-retires, because
  TypeScript errors (TS2578) when the error it covers goes away, the
  `#[expect]` property. `@ts-ignore` suppresses forever and silently,
  and biome's noTsIgnore already bans it org-wide. `@ts-nocheck`
  silences a WHOLE FILE, the crate-level `#![allow]` in a new costume,
  and nothing catches it: biome ran clean over a file containing one.
  No compiler flag defeats either, so the belt reads the text, exactly
  as it does for clippy's crate-level allows.
- `@ts-expect-error` with no written reason after it: the line ends
  there, or the comment does (`/* @ts-expect-error */`).
- A package.json tracked and no node_modules: a check against absent
  types is not a weaker check, it is a green one that resolved nothing.
  The package.json `mise lock` writes for a tool, under `.mise/locks/`,
  is not the repository's: mise installs what it names (#3280).
- tsc's own red on a project, with its status: tsc printed why. tsc
  runs only with a project, itself and the dependencies' types, and
  judges every project.
- Tracked TypeScript no project's program lists, judged only when every
  project's program was listed: a project tsc refuses may be a config
  it cannot read.

Neither a tsconfig tsc cannot parse nor `references` is asked of the
config before the run (#2191, measured on tsc 7.1.2). The first is
tsc's own red under `-p`, by its diagnostic (TS1005, TS5023, TS6046,
TS5024, TS5083). References are never followed: a project declaring
them beside a program of its own is tsc's red, because the config it
names must be composite (TS6306) and may not state `noEmit` (TS6310),
which `lint:tsconfig-dials` makes every config state; and a solution
config (`files: []`) checks nothing while each project it names is
checked on its own.

Usage: belt types-lint
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

from belt import decoded, findings, tracked, tsconfig, workflow_command
from belt.selections import NOT_LOCK_TREES, VENDOR
from belt.skipped import skipped
from belt.tree import MISE

TASK = "lint:types"
SOURCES = (VENDOR, "*.ts", "*.tsx", "*.mts", "*.cts")
MANIFESTS = (NOT_LOCK_TREES, "package.json", "*/package.json")
NOCHECK = re.compile(rb"@ts-nocheck")
# A directive whose line or comment ends after it: no reason written.
BARE = re.compile(rb"@ts-expect-error\s*(?:\*/|$)")


def flag_words(text: str) -> list[str]:
    """Read the org's tsc flags, as the command line takes them.

    Returns:
        Every word of the flags file's text outside its comments, in order.

    """
    words: list[str] = []
    for line in decoded.lines(text):
        words.extend(line.partition("#")[0].split())
    return words


def marked(paths: list[str], pattern: re.Pattern[bytes]) -> list[str]:
    """Find each line a pattern matches.

    Returns:
        `<path>:<line>:<text>` for each, in the paths' order; a file
        that cannot be read (tracked, deleted from the tree) has none.

    """
    found: list[str] = []
    for path in paths:
        try:
            data = Path(path).read_bytes()
        except OSError:
            continue
        for number, line in enumerate(data.split(b"\n"), 1):
            if pattern.search(line):
                text = line.decode(errors="replace")
                found.append(f"{path}:{number}:{text}")
    return found


def suppressions(sources: list[str]) -> None:
    """Refuse the suppressions the compiler cannot retire."""
    banned = marked(sources, NOCHECK)
    if banned:
        findings.finding(
            "",
            "@ts-nocheck disables checking for an entire file",
            [
                *banned,
                (
                    "use @ts-expect-error with a written reason on the single line "
                    "that needs it"
                ),
            ],
        )
    bare = marked(sources, BARE)
    if bare:
        findings.finding(
            "",
            "@ts-expect-error without a written reason",
            [
                *bare,
                (
                    "the compiler retires the directive when the error goes; it "
                    "cannot supply the why"
                ),
            ],
        )


def listed(listing: bytes, here: str) -> set[str]:
    """Read the files a `--listFilesOnly` run names, one a line.

    Returns:
        Each as git's listing spells it, UTF-8 or not, relative to `here`
        where it lies under it.

    """
    prefix = f"{here}/"
    names = os.fsdecode(listing).split("\n")
    return {name.removeprefix(prefix) for name in names if name}


def check(configs: list[str], flags: list[str]) -> tuple[int, set[str]]:
    """Check each project, and list what each one's program holds.

    Returns:
        tsc's status on the first project it reds (0 when none does),
        and every file the programs it listed hold.

    """
    status = 0
    seen: set[str] = set()
    here = str(Path.cwd())
    # tsc is Go, whose working directory is $PWD where that names this
    # one: stated, its listing is prefixed by `here`, symlinks and all. A
    # check's status is the same from either name.
    env = os.environ | {"PWD": here}
    with tempfile.TemporaryDirectory() as work:
        for count, cfg in enumerate(configs):
            info = str(Path(work) / f"{count}.tsbuildinfo")
            done = subprocess.run(["tsc", "-p", cfg, "--tsBuildInfoFile", info, *flags])
            if done.returncode != 0:
                status = status or done.returncode
                continue
            # Listed, not checked again. `--noEmit` because a config may
            # hold an option that is legal only with it.
            files = subprocess.run(
                ["tsc", "-p", cfg, "--noEmit", "--listFilesOnly"],
                capture_output=True,
                env=env,
            )
            if files.returncode != 0:
                workflow_command.say_lines(decoded.shown_text(files.stdout))
                status = status or files.returncode
                continue
            seen |= listed(files.stdout, here)
    return status, seen


def main(argv: list[str]) -> int:
    """Type-check every project, and hold every tracked file to one.

    Returns:
        0 clean or skipped; tsc's status on its own red; 1 on a finding.

    """
    parser = argparse.ArgumentParser(
        prog="belt types-lint", description="the org's TypeScript type check"
    )
    parser.parse_args(argv)

    before = findings.written()
    sources = tracked.tracked(*SOURCES)
    if not sources:
        return skipped("no TypeScript tracked")
    configs = tsconfig.projects()
    if not configs:
        findings.finding(
            "",
            (
                "TypeScript is tracked but no tsconfig.json is — copy "
                "scaffold/tsconfig.json"
            ),
            [
                (
                    "tsc refuses a file list when a project exists, so a project "
                    "is how the org checks"
                )
            ],
        )
    no_compiler = missing_compiler()
    suppressions(sources)
    no_types = uninstalled()
    # tsc reads a project, and resolves each dependency's types.
    if not configs or no_compiler or no_types:
        return 1
    flags = flag_words(decoded.text_file(MISE / "tsc-flags.txt"))
    status, seen = check(configs, flags)
    if status:
        return status
    escaped = sorted(set(sources) - seen)
    if escaped:
        findings.finding(
            "",
            "tracked TypeScript that no project checks",
            [
                *escaped,
                (
                    "add it to a project's include, or give it a project — an "
                    "excluded file is"
                ),
                "unchecked, and the gate cannot tell that apart from checked-and-clean",
            ],
        )
    if findings.written() > before:
        return 1
    covered = len(set(sources))
    workflow_command.say(
        f"{TASK}: {len(configs)} project(s) checked, {covered} files covered"
    )
    return 0


def missing_compiler() -> bool:
    """Refuse a check with no tsc to run it.

    Returns:
        True after a finding: the belt's tsc is not on PATH.

    """
    try:
        tsconfig.require()
    except findings.RefusedError as refused:
        refused.write()
        return True
    return False


def uninstalled() -> bool:
    """Refuse a check that would resolve no dependency's types.

    Returns:
        True after a finding: a package.json tracked, no node_modules.

    """
    if tracked.tracked(*MANIFESTS) and not Path("node_modules").is_dir():
        findings.finding(
            "",
            "dependencies are not installed, so their types cannot be read",
            [
                (
                    "install from the tracked lockfile before checking (a check "
                    "against absent types"
                ),
                "is not a weaker check, it is a green one that resolved nothing)",
            ],
        )
        return True
    return False
