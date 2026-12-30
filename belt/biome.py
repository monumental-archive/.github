"""Run biome over a repository against the org's generated config.

`lint:biome` (`belt biome lint`) and `fix:biome` (`belt biome fix`),
moved from their task bodies with #2191; and `lint:biome-types` (`belt
biome types`), which judges every rule where the repository's dependencies
are installed (#3550). `lint` starts before they are, so where a package.json
is tracked, and `types` therefore runs, it skips the two domains whose rules
read a project's packages (#3610).

All read the same files and the same config, composed by
belt/biome_config.py and kept at one place in the tree that git ignores
(belt/scratch.py, #3858): `lint:biome`'s file comment says why the config
sits in the tree and is never handed over from the belt's directory. The
file stays when the run ends, and the next run writes it only where its
bytes differ, so tasks side by side on one tree read one config that does
not change under them. A tree `mise lock` writes under `.mise/locks/` is in
no list (#3280): the lock holds its digest, so a rewrite by `fix` would
break the install.

In order, for each:

- Nothing biome parses is tracked: a skip.
- A biome config other than the root `biome.json` is tracked: refused.
  A nested config takes `root: false` + `extends` and may then switch a
  rule off in one subtree, which biome's own monorepo guide
  demonstrates; the org has no such surface. A `.jsonc` root is
  refused for the plainer reason: one shape, one name.
- `types` first: no package.json tracked is a skip, and one tracked with
  nothing installed is refused, both as lint:types has it.
- `lint` only: a file-wide suppression (belt/biome_suppressions.py).
- Every refusal above is raised together, one group (#2500, #2706).
- The config is generated; a finding there ends the run.

Then `fix` runs `biome check --write` (safe fixes only, never
`--unsafe`: `fix:biome`'s file) with the JSON
reporter, on the fixer contract (#2496): biome exits 1 for a finding
left, a file it cannot parse and a config it refuses alike, and writes
its report in the first two only, so a summary read is 0 (what remains
is lint:biome's to report) and no summary is biome's status. `lint`
runs `biome ci` with the JSON reporter, and reads
the summary's counts: every severity fails, info included, and so does a
file biome could not read, which it counts as skipped and may end 0 on
(#3665). A run in which biome read no file, as of a tree whose one file is
a lockfile it leaves alone, is the skip above, for each. Under `--skip`
biome reports no unused ignore, so those too are `types`' to report where it
runs. A biome that wrote no report did not run its check, and the finding
says so with its status (#3846). The reporter is experimental and may move
in a PATCH release, so a summary not of the shape read here is a finding
rather than a zero, and a report that is no JSON document is a finding
naming why. Where biome judged and the task is red, the human report is
printed by a second `biome ci`.

Usage: belt biome {lint,types,fix}
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

from belt import (
    biome_config,
    biome_suppressions,
    findings,
    scratch,
    tool_run,
    tracked,
    types_lint,
    workflow_command,
)
from belt.decoded import (
    AbsentError,
    UndecodableError,
    as_array,
    as_object,
    as_str,
    is_object,
    json_file,
)
from belt.selections import NOT_LOCK_TREES, VENDOR
from belt.skipped import skipped

FILES = (
    VENDOR,
    NOT_LOCK_TREES,
    *("*.js", "*.jsx", "*.mjs", "*.cjs", "*.ts", "*.tsx", "*.mts", "*.cts"),
    *("*.json", "*.jsonc", "*.css", "*.graphql", "*.gql"),
)
NESTED = ("biome.jsonc", "*/biome.json", "*/biome.jsonc")
# The generated config's name. Not `biome.json`, which biome looks for itself.
CONFIG = "biome-org.generated.json"
# The skip of a tree with no file for biome.
NOTHING = "nothing biome parses is tracked"
# The category of a diagnostic that says biome could not read its file: one
# that is no text, or that it may not open (measured on 2.6.11).
UNREAD = "fs/io"
# biome's domains whose rules read a project's packages.
PACKAGE_DOMAINS = ("project", "types")
# Each mode, and the task whose command it is.
TASKS = {"lint": "lint:biome", "types": "lint:biome-types", "fix": "fix:biome"}


class Args(argparse.Namespace):
    """The parsed command line, typed."""

    mode: str


class Summary(NamedTuple):
    """The counts read of biome's JSON summary, each by its own key."""

    errors: int
    warnings: int
    infos: int
    skipped: int
    changed: int
    unchanged: int

    def idle(self) -> bool:
        """Say whether biome found nothing because it read no file.

        Returns:
            True where every count is zero.

        """
        return not any(self)


def held(task: str, paths: list[str]) -> None:
    """Refuse a tree whose biome configs are not the belt's to read.

    Every check runs, and every refusal is raised together after the
    last (#2500).

    Raises:
        ExceptionGroup: each refusal, a `findings.RefusedError`.

    """
    refused: list[findings.RefusedError | ExceptionGroup[findings.RefusedError]] = []
    nested = tracked.tracked(*NESTED)
    if nested:
        refused.append(
            findings.RefusedError(
                (
                    "a repo declares its biome domains in a root biome.json and"
                    " nowhere else"
                ),
                [
                    *(f"tracked: {path}" for path in nested),
                    (
                        "a nested config takes root:false + extends and may then switch"
                        " a rule off in one"
                    ),
                    (
                        "subtree — biome's own monorepo guide demonstrates exactly"
                        " that; the org has no"
                    ),
                    (
                        "such surface. A .jsonc root is refused for the plainer"
                        " reason: one shape, one name."
                    ),
                ],
            )
        )
    if task == "lint:biome":
        try:
            biome_suppressions.check(paths)
        except* findings.RefusedError as group:
            refused.append(group)
    if refused:
        raise ExceptionGroup(task, refused)


def loaded(report: Path) -> dict[str, object] | None:
    """Load the report biome wrote.

    A report biome did not write is the loader's AbsentError, and one that
    is no JSON document its UndecodableError, which says why.

    Returns:
        The document; None for one that is no object.

    """
    document = json_file(report)
    return document if is_object(document) else None


def counts(document: dict[str, object]) -> Summary | None:
    """Read the counts from a report's summary.

    Returns:
        The counts; None when the report is not the shape read here.

    """
    summary = document.get("summary")
    if not is_object(summary):
        return None
    found = [summary.get(count) for count in Summary._fields]
    numbers = [
        n for n in found if isinstance(n, int) and not isinstance(n, bool) and n >= 0
    ]
    return Summary(*numbers) if len(numbers) == len(Summary._fields) else None


def unread(document: dict[str, object]) -> list[str]:
    """Name the files a report's diagnostics say biome did not read.

    A finding's file is not one, whatever stands beside it. A diagnostic of
    another shape is the reader's refusal, naming it.

    Returns:
        Each path, in the report's order.

    """
    paths: list[str] = []
    listed = as_array(document.get("diagnostics"), "diagnostics")
    for at, diagnostic in enumerate(listed):
        where = f"diagnostics[{at}]"
        said = as_object(diagnostic, where)
        if said.get("category") != UNREAD:
            continue
        location = as_object(said.get("location"), f"{where}: location")
        paths.append(as_str(location.get("path"), f"{where}: location.path"))
    return paths


def start(*arguments: str, stdout: int | None = None) -> int:
    """Run biome once, its output its own unless `stdout` says where it goes.

    A biome that cannot be started is `tool_run.unstarted`'s refusal.

    Returns:
        Its status.

    """
    try:
        return subprocess.run(["biome", *arguments], stdout=stdout).returncode
    except OSError as err:
        tool_run.unstarted(err, "biome")


def lint(task: str, generated: Path, paths: list[str], *, skip: tuple[str, ...]) -> int:
    """Run biome's check against the `generated` config, as `task`.

    The rules of each domain in `skip` are not judged.

    Returns:
        0 clean, or skipped where biome read no file.

    Raises:
        findings.RefusedError: no report written, one the loader refuses,
            or a summary not of the shape read here.
        ExceptionGroup: any finding of any severity, then the files biome
            could not read, each a `findings.RefusedError`.

    """
    options = [
        "--config-path",
        str(generated),
        *(f"--skip={domain}" for domain in skip),
    ]
    with tempfile.TemporaryDirectory() as work:
        report = Path(work) / "report.json"
        status = start(
            "ci",
            *options,
            "--reporter=json",
            f"--reporter-file={report}",
            *paths,
            stdout=subprocess.DEVNULL,
        )
        try:
            document = loaded(report)
        except AbsentError as err:
            raise findings.RefusedError(
                f"biome exited with status {status} and wrote no report, so nothing"
                " was judged",
                ["what biome said is above"],
            ) from err
        except UndecodableError as err:
            raise findings.RefusedError(
                f"biome's JSON report could not be read: {err}", subject=err.subject
            ) from err
    if document is None or (found := counts(document)) is None:
        raise findings.RefusedError(
            "biome's JSON summary is not the shape this task reads — the reporter is",
            [
                (
                    "experimental and may move in a PATCH release, so a shape change "
                    "fails rather than"
                ),
                (
                    "silently counting zero. Re-read the reporter output and update "
                    "the task."
                ),
            ],
        )
    if found.idle():
        return skipped(NOTHING)
    refused: list[findings.RefusedError] = []
    if found.errors + found.warnings + found.infos:
        refused.append(
            findings.RefusedError(
                f"{found.errors} error(s), {found.warnings} warning(s),"
                f" {found.infos} info(s) — every severity fails",
                ["run fix:biome for what biome can write; the rest is by hand"],
            )
        )
    if found.skipped:
        refused.append(
            findings.RefusedError(
                f"biome could not read {found.skipped} file(s), so nothing judged them",
                unread(document),
            )
        )
    if refused:
        start("ci", *options, *paths)
        raise ExceptionGroup(task, refused)
    workflow_command.say(
        f"{task}: clean across {found.changed + found.unchanged} files"
    )
    return 0


def fix(generated: Path, paths: list[str]) -> int:
    """Apply biome's safe fixes against the `generated` config.

    Returns:
        0 when biome wrote its summary, whatever it found, or read no
        file, which is the skip; else biome's status.

    """
    with tempfile.TemporaryDirectory() as work:
        report = Path(work) / "report.json"  # pragma: no mutate -- only biome reads it
        status = start(
            "check",
            "--config-path",
            str(generated),
            "--write",
            "--reporter=json",
            f"--reporter-file={report}",
            *paths,
        )
        try:
            document = loaded(report)
        except UndecodableError:
            # No report, or one unreadable, is lint:biome's to report (#2496).
            return status
    if document is None or (found := counts(document)) is None:
        return status
    return skipped(NOTHING) if found.idle() else 0


def main(argv: list[str]) -> int:
    """Run `lint:biome`, `lint:biome-types` or `fix:biome`.

    Returns:
        0 clean, fixed or skipped, or fixed with findings left; biome's
        status when a fix cannot run; 1 after `types_lint.uninstalled`'s
        finding.

    The tree's refusals are raised before the config is generated, what
    the generator cannot read is its refusal, and a lint finding is
    `lint`'s.

    """
    parser = argparse.ArgumentParser(
        prog="belt biome", description="biome against the org's generated config"
    )
    parser.add_argument("mode", choices=TASKS)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    task = TASKS[args.mode]

    if args.mode == "types":
        if not tracked.tracked(*types_lint.MANIFESTS):
            return skipped("no package.json tracked")
        if types_lint.uninstalled():
            return 1
    paths = tracked.files(*FILES)
    if not paths:
        return skipped(NOTHING)
    held(task, paths)
    generated = scratch.kept(CONFIG, biome_config.text().encode())
    if args.mode == "fix":
        return fix(generated, paths)
    before_install = args.mode == "lint" and tracked.tracked(*types_lint.MANIFESTS)
    return lint(task, generated, paths, skip=PACKAGE_DOMAINS if before_install else ())
