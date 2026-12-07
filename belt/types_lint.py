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
- `@ts-expect-error` with no written reason after it.
- A package.json tracked and no node_modules: a check against absent
  types is not a weaker check, it is a green one that resolved nothing.
- tsc's own red on a project, with its status: tsc printed why. tsc
  runs only with a project, itself and the dependencies' types, and
  judges every project.
- Tracked TypeScript no project's program lists, judged only when every
  project's program was listed: a project tsc refuses may be a config
  it cannot read.

Neither a tsconfig tsc cannot parse nor `references` is asked of the
config before the run (#2191, measured on tsc 7.0.2). The first is
tsc's own red under `-p`, by its diagnostic (TS1005, TS5023, TS6046,
TS5024, TS5083). References are never followed: a project declaring
them beside a program of its own is tsc's red under the org's
`--noEmit` (TS6306, TS6310), and a solution config (`files: []`)
checks nothing while each project it names is checked on its own.

Usage: belt types-lint --flags <tsc-flags.txt>
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

from belt import decoded, findings, tracked, tsconfig

TASK = "lint:types"
SOURCES = (":!vendor/**", "*.ts", "*.tsx", "*.mts", "*.cts")
MANIFESTS = ("package.json", "*/package.json")
NOCHECK = re.compile(rb"@ts-nocheck")
# A directive with nothing after it but whitespace: no reason written.
BARE = re.compile(rb"@ts-expect-error\s*$")


class Args(argparse.Namespace):
    """The parsed command line, typed."""

    flags: Path


def flag_words(text: str) -> list[str]:
    """Read the org's tsc flags, as the command line takes them.

    Returns:
        Every word of the flags file's text outside its comments, in order.

    """
    words: list[str] = []
    for line in text.splitlines():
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


def suppressions(sources: list[str]) -> bool:
    """Refuse the suppressions the compiler cannot retire.

    Returns:
        True after a finding.

    """
    banned = marked(sources, NOCHECK)
    bare = marked(sources, BARE)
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
    return bool(banned or bare)


def listed(text: str, here: str) -> set[str]:
    """Read the files a `--listFiles` run names.

    Returns:
        Each, relative to `here` where it lies under it.

    """
    prefix = f"{here}/"
    return {line.removeprefix(prefix) for line in text.splitlines()}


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
            done = subprocess.run(
                [
                    "tsc",
                    "-p",  # pragma: no mutate -- tsc reads its options in any case
                    cfg,
                    "--tsBuildInfoFile",  # pragma: no mutate -- tsc reads its options in any case
                    info,
                    *flags,
                ],
            )
            if done.returncode != 0:
                status = status or done.returncode
                continue
            files = subprocess.run(
                [
                    "tsc",
                    "-p",  # pragma: no mutate -- tsc reads its options in any case
                    cfg,
                    "--noEmit",  # pragma: no mutate -- tsc reads its options in any case
                    "--noCheck",  # pragma: no mutate -- tsc reads its options in any case
                    "--listFiles",
                    "--tsBuildInfoFile",  # pragma: no mutate -- tsc reads its options in any case
                    str(Path(work) / f"{count}.info"),
                ],
                capture_output=True,
                text=True,
                env=env,
            )
            if files.returncode != 0:
                print(files.stdout, end="")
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
    parser.add_argument("--flags", type=Path, required=True)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )

    sources = tracked.tracked(*SOURCES)
    if not sources:
        print(f"{TASK}: no TypeScript tracked, skipped")
        return 0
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
    compiler = tsconfig.installed()
    red = suppressions(sources)
    missing = uninstalled()
    # tsc reads a project, and resolves each dependency's types.
    if not configs or not compiler or missing:
        return 1
    flags = flag_words(decoded.load_text(args.flags.read_bytes()))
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
        red = True
    if red:
        return 1
    covered = len(set(sources))
    print(f"{TASK}: {len(configs)} project(s) checked, {covered} files covered")
    return 0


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
