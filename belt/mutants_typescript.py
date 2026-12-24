r"""The TypeScript mutation leg: would the suite fail? (#1358, #2977).

StrykerJS changes the code one site at a time and runs the tests that
reach it; a mutant the tests still pass is a SURVIVOR, and a survivor
is a named line to fix. THE MEASURE IS "NO UNEXPLAINED SURVIVOR", NEVER
A SCORE (#1336). Red while any survivor stands. Its three outcomes, in
order (#1981): delete code it proves redundant, kill it with an
assertion, or (the code must stay and no input can tell) exclude it,
with a reason, at its site:

    // Stryker disable next-line <Mutator>: <reason>

StrykerJS's own mechanism; the belt delivers the reader, never a
record.

ADOPTION IS THE TOOL'S OWN CONFIG: a tracked root `stryker.config.json`,
which names the paths to mutate (`mutate`) and the test runner. Without
it the leg skips clean, by name. JSON only, so the leg can read it: a
tracked StrykerJS config in any other form is red, never a skip.

STRYKERJS IS THE REPOSITORY'S, from its own lockfile, under its own npm
provenance policy: `@stryker-mutator/core` and the runner plugin in
devDependencies, run from `node_modules/.bin`. The belt pins no second
copy. Under pnpm the config must name the runner in `plugins`: core,
isolated in `.pnpm/`, cannot see its sibling (measured, 10.1.1, #1358).

IN PLACE, NEVER IN THE SANDBOX (`--inPlace`). StrykerJS's sandbox copies
the working folder, ignoring .gitignore, so a `.env` in the checkout is
copied; and it links `node_modules` back to the ORIGINAL by absolute
path, so a workspace package imported by name never sees its mutant:
144 of 144 "survived" on a measured file, against 106 killed in place
(#1358). In place, nothing is copied and every import sees the mutant.
StrykerJS restores each file after; the leg refuses a tree with
uncommitted tracked changes before the run, and is red if one remains
after it. The leg passes `--inPlace` itself; the repository cannot turn
it off through the leg (ruling on #1358).

A RUNNER ONLY: refused, by name, where `CI` is unset. In place, every
mutant runs with whatever environment the tree holds, so mutated code
never runs beside a workstation's live `.env` (ruling on #1358).

THE CONFIG, before StrykerJS runs: the repository's config is the
tool's own, and the leg reads it only to refuse what buys the
denominator with no reason at any site:

- `mutate` must be a non-empty list of strings: the paths to mutate are
  the repository's, so a repository adopts its service-free code first
  and widens the list once it has measured the rest (#1358);
- `mutator.excludedMutations` drops a whole mutator everywhere;
- `ignoreStatic: true` drops every static mutant;
- `ignorers` are plugins that drop mutants by rule;
- `thresholds.break` is a score: the measure is never one, and a break
  makes StrykerJS exit non-zero over a run that judged everything.

Each is red by name. So is `incremental: true`, for another reason:
EVERY MUTANT, EVERY WEEK, incremental mode is deferred (ruling on
#1358). A runner starts with no earlier results, so it would read as on
and do nothing, and a tracked incremental file would be rewritten by
the run and red the clean-tree guard. Reopen when a full weekly run no
longer fits the job: a restored and saved incremental file outside the
tree, in its own issue. The weekly run is sharded instead (#2153), which
answers the fit; incremental would answer re-running. Nothing is
printed when the config is acceptable.

SHARDED BY FILE (#2153). StrykerJS has no sharding of its own, but its
`--mutate` takes the files to mutate, so the leg shares them out
itself. The config's `mutate` list is expanded, in order, against the
tracked files: an entry adds what it matches and an entry starting
with `!` subtracts, as StrykerJS reads the list. Matching is
StrykerJS's minimatch, spelled for `PurePosixPath.full_match`: braces
expanded, a wildcard never matching a name that starts with `.`, `\x` a
literal `x`. The result is sorted and shard `k` of MUTANTS_SHARD=k/n
(1 <= k <= n, read by belt/shard.py, #2199) takes every file whose
index `i` has `i % n == k - 1`, the round-robin cut the other legs
make. The share goes to `--mutate` as one argument: comma-separated,
each file escaped so minimatch reads it literally. Red by name: an
entry with a mutation range (`file:1-5`), which cannot be shared out by
file; an extglob, which `full_match` cannot spell; a file whose name
StrykerJS's `--mutate` cannot carry (a comma, or a trailing range); and
a list that matches no tracked file. A shard whose share is empty runs
nothing and counts zero.

TWO USES, ONE VERDICT. `audit:mutants` judges every mutant, weekly. The
gate (`gate`, `test:typescript-mutants`, #2977) judges the lines a
change adds or rewrites, by StrykerJS's own line ranges: the files of
the `mutate` list the change touches are shared out, and each goes to
`--mutate` as `file:a-b`, one range per run of lines
(belt/mutation_diff.py's `added`). A survivor there is red whoever wrote
the line. StrykerJS takes a mutant when the code it replaces lies wholly
inside a range (10.2.0, `locationIncluded`), so a change of one line of
an expression over several judges the mutants on that line, and the
weekly run the expression's own. The gate's plan asks `runners` first,
and starts none for a change that adds no line to a file of the list
(#3059).

THE GATE'S TIMEOUT IS FIXED (belt/mutation_diff.py's TIMEOUT), so a
verdict does not depend on how fast the runner ran the unmutated tests:
`--timeoutFactor 0` drops the share StrykerJS scales by a test's own
time. It adds what it measured the runner's start-up to cost, and has no
option that leaves that out, so a mutant can be given longer than the
figure and never less.

PROGRESS IN THE JOB LOG. StrykerJS's output, with its
`progress-append-only` reporter, is copied to the log as it runs, so a
shard stopped by its timeout shows how far it got; its last 40 lines
are shown again on a non-zero exit. A lost runner keeps no log at all
(#2153), so short shards are the protection there, not this.
A shard can also run out of disk, so the log says what the disk holds
(#2994). Each progress line carries the free space of the filesystem
the tree is on, `disk free: <n> MiB`. And when a shard ends, however it
ended, repo-mutants.yml runs `disk`: the free space, and, where a
`docker` is on the path, `docker system df -v` and `docker ps --size`,
each under a heading. What it cannot read it says, and it exits 0.

THE VERDICT. STRYKERJS EXITS 0 WHATEVER SURVIVES (no `thresholds.break`,
which the config may not set), so the verdict is read from its JSON
report, never its exit status; a non-zero exit is a run that judged
nothing, and red. StrykerJS 10's JSON report
(`reports/mutation/mutation.json`, mutation-testing-report-schema 1.0)
gives one `status` per mutant:

- Killed and Timeout are killed (the suite noticed, by failing or by
  hanging);
- Survived is a survivor; NoCoverage is a survivor no test reaches,
  named `not covered`: untested, never equivalent;
- Ignored is excluded when it carries its reason. StrykerJS's own
  per-site mechanism puts the reason in `statusReason`; with no reason
  StrykerJS writes the literal `Ignored using a comment` (measured,
  10.1.1), which is red as an exclusion without its reason;
- CompileError is counted on its own as not viable, never as killed: a
  checker rejected the mutant, so no test was asked anything;
- RuntimeError, Pending and anything else were not judged, and are red.

A whole run (shard `k/1`) that holds no mutant mutated nothing and is
not judged; one shard of several may hold none, when its files give no
mutant. The report is read, then removed from the tree.

Prints each survivor (file:line:column, the mutator, the change) and,
under it, each test StrykerJS ran against it, as the report's
`coveredBy` and `testFiles` name it: `tests ran: <test file>: <test
name>`, `test <id>` for an id the report does not name, or `none
recorded` (#2638). Then one summary line; given MUTANTS_SUMMARY_DIR,
writes `typescript.tsv` there for the job that states the totals, when
everything was judged:
`k/n`, the counts, and `shard`, since the excluded count is this
shard's own files'. Every red is a `findings.RefusedError`, raised
together after the last check that can run (#2500, #2706); exit 1.

    belt mutants-typescript          judge every mutant of this shard
    belt mutants-typescript gate     judge this shard of what a change adds
    belt mutants-typescript disk     say what is on the disk
"""

import argparse
import contextlib
import os
import posixpath
import re
import shlex
import shutil
import subprocess
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, findings, mutation_diff, tracked, workflow_command
from belt import shard as shard_
from belt.mutation_diff import TIMEOUT, label
from belt.skipped import Skip, skipped

if TYPE_CHECKING:
    from collections.abc import Generator

KILLED = frozenset({"Killed", "Timeout"})
NO_REASON = "Ignored using a comment"
# The leg's language: the subject of its findings.
LANGUAGE = "typescript"
# The variable the leg reads its shard from, and where it writes counts.
SHARD = "MUTANTS_SHARD"
SUMMARY = "MUTANTS_SUMMARY_DIR"
# The repository's adoption, its StrykerJS, and what StrykerJS writes.
ADOPTION = "stryker.config.json"
OTHER_CONFIGS = ("stryker.conf.*", "stryker.config.*", ".stryker.conf.*")
STRYKER = "node_modules/.bin/stryker"
REPORT = "reports/mutation/mutation.json"
# How a line of its `progress-append-only` reporter starts (10.2.0).
PROGRESS = "Mutation testing "
# How much of StrykerJS's output a run that judged nothing shows again.
TAIL = 40
MARK = "// Stryker disable next-line <Mutator>: <reason>"


class Survivor(NamedTuple):
    """A survivor's place and change, and the tests StrykerJS ran on it."""

    where: str
    # Each `<test file>: <test name>`, sorted; none when the report names none.
    tests: tuple[str, ...]


@dataclass
class Verdict:
    """What the report says, classed."""

    total: int = 0
    killed: int = 0
    excluded: int = 0
    not_viable: int = 0
    survived: list[Survivor] = field(default_factory=list)
    not_covered: list[str] = field(default_factory=list)
    unjudged: list[str] = field(default_factory=list)
    red: list[str] = field(default_factory=list)

    @property
    def green(self) -> bool:
        """Whether nothing is unexplained.

        Returns:
            True when no survivor, no unjudged mutant and no red remains.

        """
        return not (self.survived or self.not_covered or self.unjudged or self.red)


@dataclass(frozen=True)
class StrykerConfig:
    """What the leg asks of stryker.config.json, each answer read once."""

    # `mutate` is a non-empty list of non-empty paths.
    names_mutate: bool
    # `mutator.excludedMutations` is set.
    excludes_mutations: bool
    ignores_static: bool
    sets_ignorers: bool
    # `thresholds.break` is set.
    sets_break: bool
    incremental: bool


def read_config(config: object) -> StrykerConfig | None:
    """Read the settings the leg judges from a decoded config.

    Returns:
        The answers, or None when the config is not a JSON object.

    """
    if not decoded.is_object(config):
        return None
    mutate = config.get("mutate")
    mutator = config.get("mutator")
    thresholds = config.get("thresholds")
    return StrykerConfig(
        names_mutate=decoded.is_strings(mutate) and bool(mutate) and all(mutate),
        excludes_mutations=decoded.is_object(mutator)
        and bool(mutator.get("excludedMutations")),
        ignores_static=config.get("ignoreStatic") is True,
        sets_ignorers=bool(config.get("ignorers")),
        sets_break=decoded.is_object(thresholds)
        and thresholds.get("break") is not None,
        incremental=config.get("incremental") is True,
    )


def refused_settings(config: StrykerConfig | None) -> list[str]:
    """Name every setting that excludes mutants without a site's reason.

    Returns:
        One message per refused or missing setting; empty when sound.

    """
    if config is None:
        return ["is not a JSON object"]
    found: list[str] = []
    if not config.names_mutate:
        found.append(
            "names no `mutate` list — the paths to mutate are the repository's to state"
        )
    if config.excludes_mutations:
        found.append(
            "sets `mutator.excludedMutations` — it drops a mutator everywhere, with no"
            " reason at any site"
        )
    if config.ignores_static:
        found.append(
            "sets `ignoreStatic` — it drops every static mutant,"
            " with no reason at any site"
        )
    if config.sets_ignorers:
        found.append(
            "sets `ignorers` — they drop mutants by rule, with no reason at any site"
        )
    if config.sets_break:
        found.append(
            "sets `thresholds.break` — the measure is no unexplained survivor,"
            " never a score"
        )
    return found


def check_config(path: str) -> None:
    """Refuse a config that excludes without a reason at the site.

    Raises:
        findings.RefusedError: the config is not readable JSON.
        ExceptionGroup: each refused or missing setting, then the
            remedy, then `incremental`, each a `findings.RefusedError`.

    """
    try:
        config = read_config(decoded.load_json(Path(path).read_bytes()))
    except (OSError, decoded.UndecodableError) as err:
        raise findings.RefusedError(
            f"{path} is not readable JSON: {err}", subject=LANGUAGE
        ) from err
    found = refused_settings(config)
    refused = [
        findings.RefusedError(f"{path} {line}", subject=LANGUAGE) for line in found
    ]
    if found:
        refused.append(
            findings.RefusedError(
                f"record each equivalent mutant at its site instead: {MARK}",
                subject=LANGUAGE,
            )
        )
    if config is not None and config.incremental:
        refused.append(
            findings.RefusedError(
                f"{path} sets `incremental` — a runner has no earlier"
                " results, so it would read as on and do nothing; the leg runs every"
                " mutant every week (deferred, #1358)",
                subject=LANGUAGE,
            )
        )
    if refused:
        raise ExceptionGroup(path, refused)


# StrykerJS's own spelling of a mutation range (`mutate-pattern-constants`,
# 10.1.1): `file:startLine[:startColumn]-endLine[:endColumn]`.
RANGE = re.compile(r"(.*?):((\d+)(?::(\d+))?-(\d+)(?::(\d+))?)$")
EXTGLOB = re.compile(r"[?*+@!]\(")
# What minimatch reads as syntax; each is escaped to name a file literally.
SYNTAX = re.compile(r"[\\*?\[\]{}()!]")
# One character of a pattern, or a backslash and the character it escapes.
TOKEN = re.compile(r"\\.|.", re.DOTALL)
# What `full_match` spells another way: an escape, and a class's `[^`.
RESPELLED = re.compile(r"\\(.)|\[\^", re.DOTALL)


def groups(pattern: str) -> list[tuple[int, int]]:
    r"""Find every brace pair of a pattern, `\{` and `\}` never one.

    Returns:
        Each pair's opening and closing index, by opening index.

    """
    opened: list[int] = []
    pairs: list[tuple[int, int]] = []
    for token in TOKEN.finditer(pattern):
        if token[0] == "{":
            opened.append(token.start())
        elif token[0] == "}" and opened:
            pairs.append((opened.pop(), token.start()))
    return sorted(pairs)


def braces(pattern: str) -> list[str]:
    """Expand a pattern's braces as minimatch does.

    A brace with a comma is a list, `{1..3}` and `{a..c}` are ranges,
    and a brace with neither is literal, while the braces inside it
    still expand.

    Returns:
        Every pattern the braces spell, in order.

    """
    for start, end in groups(pattern):
        items = alternatives(pattern[start + 1 : end])
        if items is not None:
            head, tail = pattern[:start], pattern[end + 1 :]
            return [x for item in items for x in braces(head + item + tail)]
    return [pattern]


def span(a: int, b: int) -> list[int]:
    """Count from a to b, either way, both ends included.

    Returns:
        The values, in order from a.

    """
    return list(range(a, b + 1)) or list(range(a, b - 1, -1))


def alternatives(body: str) -> list[str] | None:
    """Split a brace's body into its alternatives.

    Returns:
        The alternatives, or None when the brace is literal.

    """
    numbers = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", body)
    if numbers:
        return [str(x) for x in span(int(numbers[1]), int(numbers[2]))]
    letters = re.fullmatch(r"([a-zA-Z])\.\.([a-zA-Z])", body)
    if letters:
        return [chr(x) for x in span(ord(letters[1]), ord(letters[2]))]
    items: list[str] = []
    depth, start = 0, 0
    for token in TOKEN.finditer(body):
        if token[0] == "{":
            depth += 1
        elif token[0] == "}":
            depth -= 1
        elif token[0] == "," and depth == 0:
            items.append(body[start : token.start()])
            start = token.end()
    return [*items, body[start:]] if items else None


def full_match_spelling(pattern: str) -> str:
    r"""Spell a minimatch glob for `PurePosixPath.full_match`.

    `\x` becomes `x`, bracketed where `x` is `*`, `?` or `[`, and a `[^`
    class becomes `[!`.

    Returns:
        The pattern `full_match` reads the same way.

    """

    def spelled(found: re.Match[str]) -> str:
        literal = found[1]
        if literal is None:
            return "[!"
        return f"[{literal}]" if literal in "*?[" else literal

    return RESPELLED.sub(spelled, pattern)


def matches(path: str, pattern: str) -> bool:
    """Say whether minimatch, with `dot: false`, matches a file to a glob.

    A name starting with `.` is matched only by a pattern part that
    itself starts with `.`, so `**` and `*` never reach one.

    Returns:
        True when the file matches.

    """
    pure = PurePosixPath(path)
    if not pure.full_match(full_match_spelling(pattern)):
        return False
    dotted = [part for part in pattern.split("/") if part.startswith(".")]
    return all(
        any(PurePosixPath(name).full_match(full_match_spelling(p)) for p in dotted)
        for name in pure.parts
        if name.startswith(".")
    )


def relative(pattern: str, root: str) -> str:
    """Resolve a pattern against the tree, as StrykerJS does.

    Returns:
        The pattern relative to the tree's top; one outside it stays
        absolute, so it matches no tracked file, each relative.

    """
    return posixpath.normpath(posixpath.join(root, pattern)).removeprefix(root + "/")


def expand(mutate: list[str], files: list[str], root: str) -> list[str]:
    """Expand `mutate` against the tracked files, in its own order.

    Returns:
        The files to mutate, sorted.

    Raises:
        findings.RefusedError: an entry has a range or an extglob, or
            the list matches no file.

    """
    chosen: set[str] = set()
    for entry in mutate:
        negate = entry.startswith("!")
        glob = entry.removeprefix("!")
        if RANGE.match(glob):
            raise findings.RefusedError(
                f"`mutate` entry '{entry}' carries a mutation range; a range"
                " cannot be shared out by file"
            )
        if EXTGLOB.search(glob):
            raise findings.RefusedError(
                f"`mutate` entry '{entry}' is an extglob, which the leg cannot expand"
            )
        globs = [relative(x, root) for x in braces(glob)]
        hit = {f for f in files if any(matches(f, g) for g in globs)}
        chosen = chosen - hit if negate else chosen | hit
    if not chosen:
        raise findings.RefusedError("`mutate` matches no tracked file")
    return sorted(chosen)


# The lines of each file a change adds: what the gate judges of it.
type Lines = dict[str, list[range]]


@dataclass(frozen=True)
class Judging:
    """What a use of the leg judges, and StrykerJS's flags for it.

    Neither is given in the weekly run: every mutant, under the tool's
    own timeout.
    """

    # None for every mutant.
    lines: Lines | None = None
    limits: tuple[str, ...] = ()


def touched() -> Judging:
    """Find what the gate judges: the lines the change adds.

    Returns:
        The lines, and the gate's timeout.

    """
    limits = ("--timeoutFactor", "0", "--timeoutMS", str(TIMEOUT * 1000))
    return Judging(mutation_diff.added(mutation_diff.measured(LANGUAGE)), limits)


def argument(files: list[str], lines: Lines | None = None) -> str:
    """Spell files as one `--mutate` argument, each read literally.

    Returns:
        The files, escaped, joined by commas; given `lines`, each file
        once per run of its lines, as StrykerJS spells a range.

    Raises:
        findings.RefusedError: a file's name cannot be carried.

    """
    for path in files:
        if "," in path or RANGE.match(path):
            raise findings.RefusedError(
                f"{path}: StrykerJS's --mutate cannot name this file (a comma,"
                " or a trailing range)"
            )
    named = {path: SYNTAX.sub(r"\\\g<0>", path) for path in files}
    if lines is None:
        return ",".join(named.values())
    return ",".join(
        f"{name}:{run.start}-{run.stop - 1}"
        for path, name in named.items()
        for run in lines[path]
    )


def population(path: str, lines: Lines | None = None) -> list[str]:
    """Read the config and name the files its `mutate` list shares out.

    Returns:
        The whole list, or given `lines` the files of it they are in.

    Raises:
        findings.RefusedError: the list cannot be shared out.

    """
    mutate = decoded.as_object(decoded.load_json(Path(path).read_bytes()), path).get(
        "mutate"
    )
    if not decoded.is_strings(mutate):
        raise findings.RefusedError(f"{path} names no `mutate` list")
    every = expand(mutate, tracked.tracked(), Path.cwd().as_posix())
    return every if lines is None else [file for file in every if file in lines]


@contextlib.contextmanager
def refusing() -> Generator[None]:
    """Refuse, under the leg's name, a list or a file that cannot be shared out.

    Yields:
        Nothing: the reading of the list runs here.

    Raises:
        findings.RefusedError: what the reading could not do, in its words.

    """
    try:
        yield
    except (OSError, findings.RefusedError) as err:
        raise findings.RefusedError(str(err), subject=LANGUAGE) from err


def summary(summary_dir: str | None, row: str) -> None:
    """Write the shard's counts for the totals job, where it reads them."""
    if not summary_dir:
        return
    Path(summary_dir).mkdir(parents=True, exist_ok=True)
    Path(summary_dir, "typescript.tsv").write_text(f"{row}\n")


def share(
    path: str, shard: str, summary_dir: str | None, lines: Lines | None = None
) -> str:
    """Cut this shard's share of the files to mutate.

    A config that cannot be read, or a shard, a list or a file's name
    that cannot be shared out, is `refusing`'s refusal.

    Returns:
        The share as one `--mutate` argument, "" when it is empty.

    """
    with refusing():
        k, n = shard_.parse(shard, SHARD) or (1, 1)
        every = population(path, lines)
        mine = every[k - 1 :: n]
        text = argument(mine, lines)
    print(f"{label(LANGUAGE)}: shard {shard}: {len(mine)} of {len(every)} files")
    if not mine:
        summary(summary_dir, f"{shard}\t0\t0\t0\t0\tshard")
    return text


@dataclass(frozen=True)
class Mutant:
    """One mutant of StrykerJS's JSON report, as the verdict reads it."""

    # Where it starts, as printed: "?" when the report leaves it out.
    line: str
    column: str
    mutator: str
    replacement: str
    status: str
    # Why it is ignored; "" when the report gives no reason.
    reason: str
    # The ids of the tests StrykerJS ran against it; none when it names none.
    covered_by: tuple[str, ...]


@dataclass(frozen=True)
class Report:
    """StrykerJS's JSON report, as the verdict reads it."""

    # Each file's mutants, by path.
    files: dict[str, tuple[Mutant, ...]]
    # Each test's id to `<test file>: <test name>`.
    tests: dict[str, str]


def optional_object(value: object, where: str) -> dict[str, object]:
    """Read an object the report may leave out.

    Returns:
        The object, or an empty one when it is absent or null.

    """
    return {} if value is None else decoded.as_object(value, where)


def optional_array(value: object, where: str) -> list[object]:
    """Read an array the report may leave out.

    Returns:
        The array, or an empty one when it is absent or null.

    """
    return [] if value is None else decoded.as_array(value, where)


def read_mutant(value: object, where: str) -> Mutant:
    """Decode one mutant of the report.

    Returns:
        The mutant; a place, mutator or replacement left out reads as
        `?`, `?` and "", and no `coveredBy` as no test.

    """
    mutant = decoded.as_object(value, where)
    location = optional_object(mutant.get("location"), f"{where}.location")
    start = optional_object(location.get("start"), f"{where}.location.start")
    line, column = start.get("line"), start.get("column")
    mutator = mutant.get("mutatorName")
    replacement = mutant.get("replacement")
    reason = mutant.get("statusReason")
    covered = optional_array(mutant.get("coveredBy"), f"{where}.coveredBy")
    return Mutant(
        line="?" if line is None else str(decoded.as_int(line, f"{where}.line")),
        column="?"
        if column is None
        else str(decoded.as_int(column, f"{where}.column")),
        mutator="?"
        if mutator is None
        else decoded.as_str(mutator, f"{where}.mutatorName"),
        replacement=""
        if replacement is None
        else decoded.as_str(replacement, f"{where}.replacement"),
        status=decoded.as_str(mutant.get("status"), f"{where}.status"),
        reason=""
        if reason is None
        else decoded.as_str(reason, f"{where}.statusReason"),
        covered_by=tuple(
            decoded.as_str(item, f"{where}.coveredBy[{index}]")
            for index, item in enumerate(covered)
        ),
    )


def read_tests(report: dict[str, object]) -> dict[str, str]:
    """Name each test of the report's `testFiles` by its id.

    Returns:
        Each test's id to `<test file>: <test name>`; none when the
        report has no `testFiles`.

    """
    names: dict[str, str] = {}
    for path, entry in optional_object(report.get("testFiles"), "testFiles").items():
        where = f'testFiles["{path}"]'
        tests = optional_object(entry, where).get("tests")
        for index, item in enumerate(optional_array(tests, f"{where}.tests")):
            at = f"{where}.tests[{index}]"
            test = decoded.as_object(item, at)
            name = decoded.as_str(test.get("name"), f"{at}.name")
            names[decoded.as_str(test.get("id"), f"{at}.id")] = f"{path}: {name}"
    return names


def read_report(report: object) -> Report | None:
    """Decode StrykerJS's JSON report: each file's mutants, and its tests.

    A field of another shape is refused by name, through `decoded`'s
    readers.

    Returns:
        The report; None when it has no `files` object.

    """
    if not decoded.is_object(report):
        return None
    files = report.get("files")
    if not decoded.is_object(files):
        return None
    out: dict[str, tuple[Mutant, ...]] = {}
    for path, entry in files.items():
        where = f'files["{path}"]'
        mutants = optional_object(entry, where).get("mutants")
        out[path] = tuple(
            read_mutant(item, f"{where}.mutants[{index}]")
            for index, item in enumerate(optional_array(mutants, f"{where}.mutants"))
        )
    return Report(files=out, tests=read_tests(report))


def site(path: str, mutant: Mutant) -> str:
    """Spell a mutant's place and change for a reader.

    Returns:
        `file:line:column: Mutator: replacement`, the replacement's
        first line only.

    """
    replacement = mutant.replacement.splitlines() or [""]
    return (
        f"{path}:{mutant.line}:{mutant.column}:"
        f" {mutant.mutator}: {replacement[0].strip()}"
    )


def class_mutant(
    verdict: Verdict, mutant: Mutant, where: str, tests: dict[str, str]
) -> None:
    """Class one mutant by its status into the verdict.

    A survivor keeps the tests that ran against it, each named from
    `tests`, or `test <id>` where the report names no such test.
    """
    status = mutant.status
    if status in KILLED:
        verdict.killed += 1
    elif status == "Survived":
        ran = sorted(tests.get(test, f"test {test}") for test in mutant.covered_by)
        verdict.survived.append(Survivor(where, tuple(ran)))
    elif status == "NoCoverage":
        verdict.not_covered.append(where)
    elif status == "Ignored":
        reason = mutant.reason.strip()
        if reason and reason != NO_REASON:
            verdict.excluded += 1
        else:
            verdict.red.append(f"excluded without a reason: {where}")
    elif status == "CompileError":
        verdict.not_viable += 1
    else:
        verdict.unjudged.append(f"{status}: {where}")


def classify(report: Report | None, *, whole: bool) -> Verdict:
    """Class every mutant of every file in the report.

    A whole run that holds no mutant mutated nothing, and is not
    judged; one shard of several may hold none, when its files have no
    mutant to give (#2153).

    Returns:
        The verdict.

    """
    verdict = Verdict()
    if report is None:
        verdict.unjudged.append("the report has no `files` object")
        return verdict
    for path in sorted(report.files):
        for mutant in report.files[path]:
            verdict.total += 1
            class_mutant(verdict, mutant, site(path, mutant), report.tests)
    if verdict.total == 0 and whole:
        verdict.unjudged.append("the report holds no mutant — nothing was mutated")
    return verdict


def judge(
    path: str, summary_dir: str | None, shard: str = "1/1", *, whole: bool = True
) -> None:
    """Read the report, print the verdict, write the counts.

    `whole` is false where only a change's lines were mutated, which may
    hold no mutant.

    Raises:
        findings.RefusedError: the report cannot be read.
        ExceptionGroup: each mutant not judged, each red, then the
            remedy, each a `findings.RefusedError`; whenever anything is
            unexplained.

    """
    try:
        report = read_report(decoded.load_json(Path(path).read_bytes()))
    except (OSError, decoded.UndecodableError) as err:
        raise findings.RefusedError(
            f"no readable report at {path}: {err}", subject=LANGUAGE
        ) from err
    verdict = classify(report, whole=whole and shard.endswith("/1"))
    for survivor in verdict.survived:
        print(f"{label(LANGUAGE)}: survived: {survivor.where}")
        for test in survivor.tests or ("none recorded",):
            print(f"    tests ran: {test}")
    for where in verdict.not_covered:
        print(f"{label(LANGUAGE)}: not covered: {where}")
    refused = [
        *(
            findings.RefusedError(f"not judged: {line}", subject=LANGUAGE)
            for line in verdict.unjudged
        ),
        *(findings.RefusedError(line, subject=LANGUAGE) for line in verdict.red),
    ]
    print(
        f"{label(LANGUAGE)}: {verdict.total} mutants, {verdict.killed} killed,"
        f" {len(verdict.survived)} survived, {len(verdict.not_covered)} not covered,"
        f" {verdict.not_viable} not viable, {verdict.excluded} excluded"
    )
    if not verdict.unjudged:
        red = len(verdict.survived) + len(verdict.not_covered)
        summary(
            summary_dir,
            f"{shard}\t{verdict.total}\t{verdict.killed}\t{red}"
            f"\t{verdict.excluded}\tshard",
        )
    if not verdict.green:
        refused.append(
            findings.RefusedError(
                "red — delete code a survivor proves redundant, kill each survivor"
                " with an assertion, add a test for each mutant no test reaches, or"
                " record an equivalent mutant at its"
                f" site: {MARK}",
                subject=LANGUAGE,
            )
        )
        raise ExceptionGroup(path, refused)


def changed() -> list[str]:
    """List the tracked files the tree holds changed, as git shows them.

    Returns:
        One `git status --porcelain` line per changed tracked file.

    """
    command = ["status", "--porcelain", "--untracked-files=no"]
    return os.fsdecode(tracked.answer("read the tree's state", command)).splitlines()


def disk_free() -> str:
    """Measure the free space of the filesystem the tree is on.

    Returns:
        `disk free: <n> MiB`.

    """
    return f"disk free: {shutil.disk_usage('.').free // 2**20} MiB"


@contextlib.contextmanager
def reading(heading: str) -> Generator[None]:
    """Print one reading of the disk under its heading, or why there is none.

    Yields:
        Nothing: the body prints the reading.

    """
    workflow_command.group(heading)
    try:
        yield
    except (OSError, subprocess.CalledProcessError) as err:
        print(f"not read: {err}")
    workflow_command.endgroup()


def disk() -> None:
    """Say what is on the disk: its free space, and what Docker holds (#2994)."""
    with reading("disk"):
        print(disk_free())
    if shutil.which("docker") is None:
        return
    for asked in (["docker", "system", "df", "-v"], ["docker", "ps", "--size"]):
        with reading(shlex.join(asked)):
            subprocess.run(asked, check=True)


def stryker(mutate: str, limits: tuple[str, ...]) -> tuple[int, list[str]]:
    """Run StrykerJS in place on the share, its output copied as it runs.

    Each progress line is copied with the free disk beside it (#2994).

    Returns:
        Its exit status and the last lines copied.

    """
    tail: deque[str] = deque(maxlen=TAIL)
    command = [
        STRYKER,
        *("run", ADOPTION, "--inPlace", "--mutate", mutate, *limits),
        *("--reporters", "json,progress-append-only"),
    ]
    with subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        errors="replace",
    ) as running:
        for line in running.stdout or ():
            copied = line
            if line.startswith(PROGRESS):
                copied = f"{line.removesuffix('\n')}, {disk_free()}\n"
            print(copied, end="", flush=True)
            tail.append(copied.removesuffix("\n"))
    return running.returncode, list(tail)


def held() -> None:
    """Hold the tree to what the leg needs before StrykerJS runs.

    Every check runs, and every refusal is raised together (#2500).

    Raises:
        ExceptionGroup: each refusal, a `findings.RefusedError`.

    """
    refused: list[findings.RefusedError | ExceptionGroup[findings.RefusedError]] = []
    if not os.environ.get("CI"):
        refused.append(
            findings.RefusedError(
                "CI is unset — mutants run in place with the tree's own environment,",
                [
                    (
                        "so this leg runs on a runner only (repo-mutants.yml),"
                        " never a workstation"
                    )
                ],
                subject=LANGUAGE,
            )
        )
    try:
        check_config(ADOPTION)
    except* findings.RefusedError as group:
        refused.append(group)
    if not os.access(STRYKER, os.X_OK):
        refused.append(
            findings.RefusedError(
                f"{ADOPTION} is tracked but {STRYKER} is missing — add",
                [
                    (
                        "@stryker-mutator/core and its runner plugin to"
                        " devDependencies, and install"
                    )
                ],
                subject=LANGUAGE,
            )
        )
    if tracked.has(REPORT):
        refused.append(
            findings.RefusedError(
                (
                    f"{REPORT} is tracked; it is StrykerJS's output, and the leg"
                    " replaces it"
                ),
                subject=LANGUAGE,
            )
        )
    refused.extend(
        findings.RefusedError(
            f"uncommitted: {item}",
            ["the leg mutates tracked files in place; it runs on a clean tree only"],
            subject=LANGUAGE,
        )
        for item in changed()
    )
    if refused:
        raise ExceptionGroup(ADOPTION, refused)


def mutated(mutate: str, shard: str, summary_dir: str | None, judging: Judging) -> None:
    """Run StrykerJS on the share and judge its report.

    Raises:
        ExceptionGroup: each tracked file StrykerJS left changed, then a
            run that judged nothing, or the verdict's refusals; each a
            `findings.RefusedError`.

    """
    report = Path(REPORT)
    report.unlink(missing_ok=True)
    status, tail = stryker(mutate, judging.limits)
    refused: list[findings.RefusedError | ExceptionGroup[findings.RefusedError]] = [
        findings.RefusedError(
            f"left changed after the run: {item}",
            [
                (
                    "StrykerJS did not restore the tree it mutated in place;"
                    " restore it with git"
                )
            ],
            subject=LANGUAGE,
        )
        for item in changed()
    ]
    if status != 0:
        refused.append(
            findings.RefusedError(
                f"StrykerJS exited {status} — nothing judged; its output:",
                [f"  {line}" for line in tail],
                subject=LANGUAGE,
            )
        )
    elif not report.is_file() or report.stat().st_size == 0:
        refused.append(
            findings.RefusedError(f"StrykerJS wrote no {REPORT}", subject=LANGUAGE)
        )
    else:
        try:
            judge(REPORT, summary_dir, shard, whole=judging.lines is None)
        except* findings.RefusedError as group:
            refused.append(group)
        finally:
            report.unlink()
    if refused:
        raise ExceptionGroup(label(LANGUAGE), refused)


def strays() -> list[findings.RefusedError]:
    """Refuse each tracked StrykerJS config the leg cannot read.

    Returns:
        One refusal per config in another form than the adoption's.

    """
    return [
        findings.RefusedError(
            f"a StrykerJS config the leg cannot read: {item}",
            [f"the leg reads {ADOPTION} only; move the config there"],
            subject=LANGUAGE,
        )
        for item in tracked.tracked(*OTHER_CONFIGS)
        if item != ADOPTION
    ]


def adoption() -> str | Skip:
    """Find the tracked config that adopts the leg: its first step (#2895).

    Returns:
        The file, or the skip where no StrykerJS config is tracked.

    Raises:
        ExceptionGroup: the tree tracks a StrykerJS config, and only in
            a form the leg cannot read; each is a
            `findings.RefusedError`.

    """
    if tracked.has(ADOPTION):
        return ADOPTION
    refused = strays()
    if refused:
        raise ExceptionGroup(label(LANGUAGE), refused)
    return Skip(f"no {ADOPTION} tracked")


def runners(base: str, count: int) -> int:
    """Say how many of the leg's runners a change needs (#3059).

    A list that cannot be shared out is `refusing`'s refusal.

    Returns:
        `count`, or 0 where the leg would skip or the change adds no
        line to a file of the `mutate` list.

    """
    if isinstance(adoption(), Skip):
        return 0
    lines = mutation_diff.added(base)
    with refusing():
        touching = population(ADOPTION, lines)
    return count if touching else 0


def run(*, gating: bool) -> int:
    """Run the leg on this shard, whole or in the gate.

    Returns:
        0 when every mutant of the shard is explained or the leg skips.

    Raises:
        ExceptionGroup: each StrykerJS config the leg cannot read, then
            the tree's refusals, each a `findings.RefusedError`.

    """
    shard = os.environ.get(SHARD) or "1/1"
    summary_dir = os.environ.get(SUMMARY)
    adopted = adoption()
    if isinstance(adopted, Skip):
        summary(summary_dir, f"{shard}\tskipped")
        return skipped(adopted.why, subject=findings.leg(label(LANGUAGE)))
    refused: list[findings.RefusedError | ExceptionGroup[findings.RefusedError]] = [
        *strays()
    ]
    try:
        held()
    except* findings.RefusedError as group:
        refused.append(group)
    if refused:
        raise ExceptionGroup(label(LANGUAGE), refused)
    judging = touched() if gating else Judging()
    mutate = share(ADOPTION, shard, summary_dir, judging.lines)
    if not mutate:
        print(f"{label(LANGUAGE)}: shard {shard}: no file to mutate, nothing run")
        return 0
    mutated(mutate, shard, summary_dir, judging)
    return 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None


def main(argv: list[str]) -> int:
    """Run the leg, or say what is on the disk.

    Returns:
        The leg's status, 0 for the disk; 2 for a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutants-typescript", description=__doc__.splitlines()[0]
    )
    modes = parser.add_subparsers(dest="mode")
    modes.add_parser("gate", help="judge the lines the change adds")
    modes.add_parser("disk", help="say what is on the disk")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.mode == "disk":
        disk()
        return 0
    return run(gating=args.mode == "gate")
