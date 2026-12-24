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

Each is red by name. The weekly run gives StrykerJS an ignorer of its
own (below), which excludes nothing: each mutant it leaves out is another
shard's, and one of the shard's own that is left out is red by name.
`incremental: true` is red too, for another reason:
EVERY MUTANT, EVERY WEEK, incremental mode is refused. A runner starts
with no earlier results, so it would read as on and do nothing, and a
tracked incremental file would be rewritten by the run and red the
clean-tree guard. Nothing is printed when the config is acceptable.

THE MUTANTS ARE LISTED BEFORE ANY TEST RUNS (#2996), by StrykerJS's own
mutation server (belt/stryker_discover.py): the weekly run's whole
population, or the gate's lines. A run names its mutants only in its report, and
a run whose tests reach no mutated file writes none, so the verdict is
read against the listing. Both uses pass `--allowEmpty`, so that such a
run is no error, and `--dryRunTimeoutMinutes 360`: before any mutant,
StrykerJS runs the tests once to learn which reaches which, and its own
limit on that run, five minutes, ended it unjudged. 360 minutes is
GitHub's cap on any job, so the job's `timeout-minutes` is the limit.
Each mutant's timeout is StrykerJS's own, scaled from the time its tests
took: under a fixed one, a mutant whose tests take longer always reads
as killed.

THE CONFIG'S `mutate` LIST is expanded, in order, against the tracked
files: an entry adds what it matches and an entry starting with `!`
subtracts, as StrykerJS reads the list. Matching is StrykerJS's
minimatch, spelled for `PurePosixPath.full_match`: braces expanded, a
wildcard never matching a name that starts with `.`, `\x` a literal `x`.
Red by name: an entry with a mutation range (`file:1-5`), since the leg
takes whole files; an extglob, which `full_match` cannot spell; and a
list that matches no tracked file.

THE WEEKLY RUN, `audit:mutants`, judges every mutant, SHARDED BY MUTANT
(#3121). The cost is in the mutants and not in the files: under a static
one, code that runs when its file is loaded, StrykerJS runs every test,
so one file's table can be more than a runner's whole work. StrykerJS
has no sharding of its own, so every shard lists the whole population
and is dealt its share of it (MUTANTS_SHARD=k/n, 1 <= k <= n, read by
belt/shard.py, #2199). A NEST is a node that mutants change and that lies
in no other such node, with all inside it, and each is cut once
(`pieces`): the outermost node's own mutants are one piece, and each node
directly inside it, with all inside that, is one. Shard `k` takes every
piece whose index `i` has `i % n == k - 1`, the round-robin cut the other
legs make. A shard with nothing to judge runs nothing.

StrykerJS takes a range of code and never one mutant, and a range that
holds a nest's outermost node holds everything inside it. So the shard's
run reads a config the leg writes, outside the tree: the repository's,
with `mutate` the places of its pieces, and the belt's Ignore plugin
(belt/stryker_dealt.mjs) in `appendPlugins` and `ignorers`. THE PLUGIN IS
TOLD WHAT IS THE SHARD'S OWN, NOT WHAT TO SKIP: it ignores a node that
holds none of the shard's own live mutants, those no site excludes.
Skipping the others' nodes by name brings back mutants no listing holds:
StrykerJS drops the mutant that removes a call (`f("a");`) where another
stands inside it, and does not count an ignored one (10.2.0,
`applyMutantFilters`). No nest is cut below its first level: a node is
ignored only where it holds nothing of the shard's own, so a shard dealt
the outermost node and one two levels down would run the mutants of the
node between, which are another's.

THE GATE (`gate`, `test:typescript-mutants`, #2977) judges the lines a
change adds or rewrites, by StrykerJS's own line ranges: each file of
the `mutate` list the change touches goes to `--mutate` as `file:a-b`,
one range per run of lines (belt/mutation_diff.py's `added`), escaped so
minimatch reads it literally. A file whose name StrykerJS's command line
cannot carry (a comma, or a trailing range) is red by name. A survivor
there is red whoever wrote the line. StrykerJS takes a mutant when the
code it replaces lies wholly inside a range (10.2.0,
`locationIncluded`), so a change of one line of an expression over
several judges the mutants on that line, and the weekly run the
expression's own.

THE GATE SHARES OUT THE TESTS, NOT THE CODE (#2996). StrykerJS's first
run is every test that imports a mutated file, one file at a time, so
where most tests reach the code through one entry point that run is
nearly the whole suite, however few files are mutated. Shares of the
code repeat it on every runner; shares of the tests divide it. So every
shard is handed the same lines, and shard `k` of `n` takes every test
file whose index `i` has `i % n == k - 1` of the sorted `vitest list
--filesOnly --json`, through StrykerJS's own `--testFiles`. A shard with
no test file runs nothing, and nor does any where the lines hold no
mutant (a comment's, a type's): the first run would judge nothing.
NO SHARD JUDGES: a mutant one shard's tests leave alive another's may
kill. Each writes `typescript-<k>-of-<n>.json` into MUTANTS_SUMMARY_DIR
(its listing, its report or null, and what the cap left out) and is red
only when StrykerJS fails, lists nothing that
reads, or leaves the tree changed. `verdict` then judges them all, in a
job of its own, and is red by name where a shard of `n` wrote no result
or listed other mutants than the first.

HOW MUCH THE GATE JUDGES. The plan asks `runners` first (#3059): none
for a change that adds no line to a file of the list, and the
repository's count for any other (#3115). The gate judges the first CAP
of those lines, in path order, a run that crosses the cap cut at it.
`verdict` names each range left out in its log and the run's summary,
and the weekly run judges it.

ONE JOB LISTS BEFORE SEVERAL RUNNERS START (#3115). The plan cannot say
whether those lines hold a mutant: it has no `node_modules`, so no
StrykerJS. Where the count is above 1, `listing` does, in a job of its
own: it writes the count of mutants to the step's output `mutants`, and
no runner starts for 0, nor `verdict`, so it then names what the cap
left out itself. It lists what `gate` lists, through the one function
both call (`listed`).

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

THE VERDICT, ONE FUNCTION FOR BOTH USES (`classify`). STRYKERJS EXITS 0
WHATEVER SURVIVES (no `thresholds.break`, which the config may not set),
so the verdict is never its exit status; a non-zero exit is a run that
judged nothing, and red. It is read from the listing and any number of
JSON reports (`reports/mutation/mutation.json`,
mutation-testing-report-schema 1.0), the weekly shard's one or every
gate shard's. A mutant is its file, mutator, place and replacement, and
the first of these that holds is its class:

- Killed or Timeout in any report: killed (the suite noticed, by failing
  or by hanging);
- a status that judges nothing in any report (RuntimeError, Pending,
  anything unknown): not judged, and red;
- Survived in any report: a survivor, with every test that ran on it;
- Ignored in the listing: excluded when it carries its reason.
  StrykerJS's own per-site mechanism puts the reason in `statusReason`;
  with no reason StrykerJS writes the literal `Ignored using a comment`
  (measured, 10.1.1), which is red as an exclusion without its reason;
- Ignored in a report and not in the listing: not judged, and red, since
  something other than its site left it out;
- CompileError in any report: counted on its own as not viable, never as
  killed: a checker rejected the mutant, so no test was asked anything;
- no test reached it (NoCoverage, or in no report): `not covered`,
  untested and never equivalent, and red as a survivor is.

A weekly shard's listing is what it was dealt. A mutant in a report and
not in the listing was not judged, and is red; but in a weekly shard's
report one that is Ignored, whatever the reason, is passed over: no test
ran on it here, and the shard it is dealt to judges it.
A whole weekly run (shard `1/1`) whose listing is empty mutated nothing
and is not judged; one shard of several, or a change, may hold no mutant.
Each report is read, then removed from the tree.

Prints each survivor (file:line:column, the mutator, the change) and,
under it, each test StrykerJS ran against it, as the reports'
`coveredBy` and `testFiles` name it: `tests ran: <test file>: <test
name>`, `test <id>` for an id the report does not name, or `none
recorded` (#2638). Then one summary line. Given MUTANTS_SUMMARY_DIR, a
weekly shard writes `typescript.tsv` there for the job that states the
totals, when everything was judged:
`k/n`, the counts, and `shard`, since the excluded count is of what this
shard was dealt. Every red is a `findings.RefusedError`, raised
together after the last check that can run (#2500, #2706); exit 1.

    belt mutants-typescript                judge every mutant of this shard
    belt mutants-typescript listing        count the mutants of the lines the
                                           gate judges, for GITHUB_OUTPUT
    belt mutants-typescript gate           run this shard's tests on what a
                                           change adds, and keep the result
    belt mutants-typescript verdict <dir>  judge every gate shard's result
    belt mutants-typescript disk           say what is on the disk
"""

import argparse
import contextlib
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import tempfile
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    decoded,
    findings,
    inputs,
    mutation_diff,
    shard_runner,
    stryker_discover,
    tracked,
    workflow_command,
)
from belt import shard as shard_
from belt.mutation_diff import label
from belt.skipped import Skip, skipped
from belt.stryker_discover import Listing, Mutant, Selection, literal

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Mapping

KILLED = frozenset({"Killed", "Timeout"})
# Every status a judged mutant's report gives it; any other judged nothing.
JUDGED = KILLED | {"Survived", "NoCoverage", "Ignored", "CompileError"}
NO_REASON = "Ignored using a comment"
# The leg's language: the subject of its findings.
LANGUAGE = "typescript"
# The variable the leg reads its shard from, and where it writes its counts,
# or in the gate its result.
SHARD = "MUTANTS_SHARD"
SUMMARY = "MUTANTS_SUMMARY_DIR"
# The repository's adoption, its StrykerJS, and what StrykerJS writes.
ADOPTION = "stryker.config.json"
OTHER_CONFIGS = ("stryker.conf.*", "stryker.config.*", ".stryker.conf.*")
STRYKER = "node_modules/.bin/stryker"
REPORT = "reports/mutation/mutation.json"
# What both uses pass. A run whose tests reach no mutated file is no error:
# the listing judges it. The limit on a first run is GitHub's own cap on
# any job, so the job's `timeout-minutes` is what ends a slow one.
ALWAYS = ("--allowEmpty", "--dryRunTimeoutMinutes", "360")
# The plugin that leaves out what is dealt to another shard, the name it
# goes by, and the variable and the file that tell it the shard's own.
PLUGIN = Path(__file__).with_name("stryker_dealt.mjs")
DEALT = "dealt"
LIVE = "MUTANTS_LIVE"
LIVE_FILE = "live.json"
# The repository's own vitest, asked for its test files.
VITEST = ("node_modules/.bin/vitest", "list", "--filesOnly", "--json")
# One gate runner's result, by its shard.
RESULT = re.compile(r"typescript-(\d+)-of-(\d+)\.json")
# The most added lines the gate judges; the weekly run judges the rest.
CAP = 1000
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
                " mutant every week (#1358)",
                subject=LANGUAGE,
            )
        )
    if refused:
        raise ExceptionGroup(path, refused)


# StrykerJS's own spelling of a mutation range (`mutate-pattern-constants`,
# 10.1.1): `file:startLine[:startColumn]-endLine[:endColumn]`.
RANGE = re.compile(r"(.*?):((\d+)(?::(\d+))?-(\d+)(?::(\d+))?)$")
EXTGLOB = re.compile(r"[?*+@!]\(")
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
                f"`mutate` entry '{entry}' carries a mutation range; the leg"
                " takes whole files"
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


def ranges(path: str, runs: Iterable[range]) -> list[str]:
    """Spell runs of a file's lines, as StrykerJS spells a range.

    Returns:
        One `<path>:<first>-<last>` per run.

    """
    return [f"{path}:{run.start}-{run.stop - 1}" for run in runs]


def argument(selection: Selection) -> str:
    """Spell files as one argument of StrykerJS's, each read literally.

    Returns:
        The files, escaped, joined by commas; one selected by its lines
        is named once per run of them.

    Raises:
        findings.RefusedError: a file's name cannot be carried.

    """
    for path in selection:
        if "," in path or RANGE.match(path):
            raise findings.RefusedError(
                f"{path}: StrykerJS's command line cannot name this file (a comma,"
                " or a trailing range)",
                subject=LANGUAGE,
            )
    return ",".join(
        name
        for path, runs in selection.items()
        for name in (ranges(literal(path), runs) or [literal(path)])
    )


def capped(lines: Lines) -> tuple[Lines, Lines]:
    """Cut what the gate judges at CAP lines, in the order given.

    Returns:
        The lines judged, and those left to the weekly run; a run that
        crosses the cap is cut at it.

    """
    judged: Lines = {}
    left: Lines = {}
    room = CAP
    for path, runs in lines.items():
        for run in runs:
            for into, part in ((judged, run[:room]), (left, run[room:])):
                if part:
                    into.setdefault(path, []).append(part)
            room -= len(run[:room])
    return judged, left


def settings(path: str) -> dict[str, object]:
    """Read a config whole.

    Returns:
        The config's keys, decoded.

    """
    return decoded.as_object(decoded.load_json(Path(path).read_bytes()), path)


def population(path: str, lines: Lines | None = None) -> list[str]:
    """Read the config and name the files its `mutate` list holds.

    Returns:
        The whole list, or given `lines` the files of it they are in.

    Raises:
        findings.RefusedError: the list cannot be expanded.

    """
    mutate = settings(path).get("mutate")
    if not decoded.is_strings(mutate):
        raise findings.RefusedError(f"{path} names no `mutate` list")
    every = expand(mutate, tracked.tracked(), Path.cwd().as_posix())
    return every if lines is None else [file for file in every if file in lines]


@contextlib.contextmanager
def refusing() -> Generator[None]:
    """Refuse, under the leg's name, a list or a file that cannot be read.

    Yields:
        Nothing: the reading of the list runs here.

    Raises:
        findings.RefusedError: what the reading could not do, in its words.

    """
    try:
        yield
    except (OSError, findings.RefusedError) as err:
        raise findings.RefusedError(str(err), subject=LANGUAGE) from err


def written(directory: str, name: str, text: str) -> None:
    """Write one file into a directory a job hands on, made where it is not."""
    Path(directory).mkdir(parents=True, exist_ok=True)
    Path(directory, name).write_text(text)


def summary(summary_dir: str | None, row: str) -> None:
    """Write the shard's counts for the totals job, where it reads them."""
    if summary_dir:
        written(summary_dir, "typescript.tsv", f"{row}\n")


class Place(NamedTuple):
    """Where a mutant's code is: a node of the listing's.

    Its columns count from 1, and `end_column` is one past the last.
    """

    path: str
    line: int
    column: int
    end_line: int
    end_column: int

    def from_0(self) -> Place:
        """Count the columns from 0, as StrykerJS reads a range and a node.

        Returns:
            The same place, its columns one less (10.2.0).

        """
        return self._replace(column=self.column - 1, end_column=self.end_column - 1)

    def within(self, other: Place) -> bool:
        """Say whether this code lies in the other's, or is the same.

        Returns:
            True when no part of it is outside.

        """
        return (
            self.path == other.path
            and (other.line, other.column) <= (self.line, self.column)
            and (self.end_line, self.end_column) <= (other.end_line, other.end_column)
        )


class Piece(NamedTuple):
    """What one shard is dealt whole: a node, and the mutants of it dealt."""

    place: Place
    mutants: list[Mutant]


def place(mutant: Mutant) -> Place:
    """Read where a mutant's code is.

    Returns:
        The place.

    """
    path, line, column, end_line, end_column, _, _ = mutant
    return Place(path, line, column, end_line, end_column)


def reading_order(mutant: Mutant) -> tuple[str, int, int, int, int]:
    """Order mutants by file, then place, a node before what is inside it.

    Returns:
        The sort key.

    """
    path, line, column, end_line, end_column = place(mutant)
    return path, line, column, -end_line, -end_column


def pieces(listing: Iterable[Mutant]) -> list[Piece]:
    """Cut each nest once: its outermost node, and each node directly inside.

    The outermost node's piece is its own mutants; one directly inside it
    keeps every mutant inside that. No level below is cut: a shard dealt
    the outermost node and one two levels down would run the mutants of
    the node between.

    Returns:
        The pieces, in the listing's order.

    """
    cut: list[Piece] = []
    nest: Place | None = None
    for mutant in sorted(listing, key=reading_order):
        here = place(mutant)
        if nest is None or not here.within(nest):
            nest = here
            cut.append(Piece(here, []))
        elif here != nest and (cut[-1].place == nest or not here.within(cut[-1].place)):
            cut.append(Piece(here, []))
        cut[-1].mutants.append(mutant)
    return cut


def spelled(place: Place) -> str:
    """Spell a place as an entry of `mutate`: a range of one file.

    Returns:
        The entry, the file read literally.

    """
    path, line, column, end_line, end_column = place.from_0()
    return f"{literal(path)}:{line}:{column}-{end_line}:{end_column}"


def dealt_config(config: dict[str, object], dealt: list[Piece]) -> dict[str, object]:
    """Write the config of a shard's run: the repository's, on what is dealt.

    Returns:
        The config, every key of the repository's kept but `mutate`.

    """
    appended = optional_array(config.get("appendPlugins"), "appendPlugins")
    return config | {
        "mutate": [spelled(piece.place) for piece in dealt],
        "appendPlugins": [*appended, str(PLUGIN)],
        "ignorers": [DEALT],
    }


def live_places(listing: Listing) -> dict[str, list[dict[str, object]]]:
    """Name where each mutant to judge is, as the plugin reads it.

    Returns:
        Each file, by its absolute path, and its places, each spelled as
        Babel spells a node's `loc`; no place of a mutant its site excludes.

    """
    live: dict[str, list[dict[str, object]]] = {}
    for one in sorted({place(m) for m, reason in listing.items() if reason is None}):
        path, line, column, end_line, end_column = one.from_0()
        live.setdefault(str(Path.cwd() / path), []).append({
            "start": {"line": line, "column": column},
            "end": {"line": end_line, "column": end_column},
        })
    return live


class Outcome(NamedTuple):
    """What one run of StrykerJS made of one mutant."""

    status: str
    # Each test it ran against the mutant, `<test file>: <test name>`.
    tests: tuple[str, ...]


# A run's report, as the verdict reads it: each mutant and its outcome.
type Report = list[tuple[Mutant, Outcome]]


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


def read_outcome(
    mutant: dict[str, object], where: str, tests: dict[str, str]
) -> Outcome:
    """Decode what a run made of one mutant of its report.

    Returns:
        Its status, and each test of its `coveredBy` by name from
        `tests`, or `test <id>` where the report names no such test.

    """
    covered = optional_array(mutant.get("coveredBy"), f"{where}.coveredBy")
    ids = [
        decoded.as_str(item, f"{where}.coveredBy[{index}]")
        for index, item in enumerate(covered)
    ]
    return Outcome(
        decoded.as_str(mutant.get("status"), f"{where}.status"),
        tuple(tests.get(test, f"test {test}") for test in ids),
    )


def read_report(report: object, source: str) -> Report:
    """Decode StrykerJS's JSON report, or the none of a run no test reached.

    Returns:
        Each mutant of it and its outcome; none for no report.

    Raises:
        findings.RefusedError: it has another shape, naming `source` and
            the field.

    """
    if report is None:
        return []
    try:
        document = decoded.as_object(report, "the report")
        tests = read_tests(document)
        return [
            (mutant, read_outcome(value, where, tests))
            for mutant, value, where in stryker_discover.mutants(document.get("files"))
        ]
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"no readable report at {source}: {err}", subject=LANGUAGE
        ) from err


def site(mutant: Mutant) -> str:
    """Spell a mutant's place and change for a reader.

    Returns:
        `file:line:column: Mutator: replacement`, the replacement's
        first line only.

    """
    replacement = mutant.replacement.splitlines() or [""]
    return (
        f"{mutant.path}:{mutant.line}:{mutant.column}:"
        f" {mutant.mutator}: {replacement[0].strip()}"
    )


def class_mutant(
    verdict: Verdict, where: str, reason: str | None, outcomes: list[Outcome]
) -> None:
    """Class one listed mutant into the verdict, by every run's outcome.

    One run that killed it is enough, since each run holds a share of the
    tests; a survivor keeps the tests of every run that ran against it.
    `reason` is the listing's: None where the site excludes nothing.
    """
    statuses = {outcome.status for outcome in outcomes}
    unjudged = sorted(statuses - JUDGED)
    if statuses & KILLED:
        verdict.killed += 1
    elif unjudged:
        verdict.unjudged.append(f"{', '.join(unjudged)}: {where}")
    elif "Survived" in statuses:
        ran = {test for outcome in outcomes for test in outcome.tests}
        verdict.survived.append(Survivor(where, tuple(sorted(ran))))
    elif reason is not None:
        if reason.strip() in {"", NO_REASON}:
            verdict.red.append(f"excluded without a reason: {where}")
        else:
            verdict.excluded += 1
    elif "Ignored" in statuses:
        verdict.unjudged.append(f"Ignored, and no site excludes it: {where}")
    elif "CompileError" in statuses:
        verdict.not_viable += 1
    else:
        verdict.not_covered.append(where)


def classify(listing: Listing, reports: list[Report], *, whole: bool) -> Verdict:
    """Class every mutant StrykerJS listed by what any number of runs made of it.

    A whole run that lists no mutant mutated nothing, and is not judged;
    a share or a change may hold none (#2153). A mutant a report holds and
    the listing does not is not judged either: one of the two is not of
    the tree.

    Returns:
        The verdict.

    """
    verdict = Verdict(total=len(listing))
    outcomes: dict[Mutant, list[Outcome]] = {mutant: [] for mutant in listing}
    for mutant, outcome in (pair for report in reports for pair in report):
        if mutant in outcomes:
            outcomes[mutant].append(outcome)
        else:
            verdict.unjudged.append(f"reported and never listed: {site(mutant)}")
    for mutant in sorted(listing):
        class_mutant(verdict, site(mutant), listing[mutant], outcomes[mutant])
    if whole and not listing:
        verdict.unjudged.append("the listing holds no mutant — nothing was mutated")
    return verdict


def conclude(verdict: Verdict) -> None:
    """Print the verdict, and refuse whatever is unexplained.

    Raises:
        ExceptionGroup: each mutant not judged, each red, then the
            remedy, each a `findings.RefusedError`; whenever anything is
            unexplained.

    """
    for survivor in verdict.survived:
        print(f"{label(LANGUAGE)}: survived: {survivor.where}")
        for test in survivor.tests or ("none recorded",):
            print(f"    tests ran: {test}")
    for where in verdict.not_covered:
        print(f"{label(LANGUAGE)}: not covered: {where}")
    print(
        f"{label(LANGUAGE)}: {verdict.total} mutants, {verdict.killed} killed,"
        f" {len(verdict.survived)} survived, {len(verdict.not_covered)} not covered,"
        f" {verdict.not_viable} not viable, {verdict.excluded} excluded"
    )
    if verdict.green:
        return
    refused = [
        *(f"not judged: {line}" for line in verdict.unjudged),
        *verdict.red,
        (
            "red — delete code a survivor proves redundant, kill each survivor"
            " with an assertion, add a test for each mutant no test reaches, or"
            f" record an equivalent mutant at its site: {MARK}"
        ),
    ]
    raise ExceptionGroup(
        label(LANGUAGE),
        [findings.RefusedError(line, subject=LANGUAGE) for line in refused],
    )


def judge(
    listing: Listing, report: Report, k: int, n: int, summary_dir: str | None
) -> None:
    """Judge a weekly shard's one run, its counts written where all was judged.

    `listing` is what the shard was dealt. Another mutant its report
    holds is another shard's to judge where no test ran on it here, and
    is not judged where one did. What is unexplained is `conclude`'s
    refusal.
    """
    own = [(mutant, outcome) for mutant, outcome in report if mutant in listing]
    verdict = classify(listing, [own], whole=n == 1)
    verdict.unjudged.extend(
        f"{outcome.status}, and not dealt to this shard: {site(mutant)}"
        for mutant, outcome in report
        if mutant not in listing and outcome.status != "Ignored"
    )
    if not verdict.unjudged:
        red = len(verdict.survived) + len(verdict.not_covered)
        summary(
            summary_dir,
            f"{k}/{n}\t{verdict.total}\t{verdict.killed}\t{red}"
            f"\t{verdict.excluded}\tshard",
        )
    conclude(verdict)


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


def stryker(
    config: str, selecting: Iterable[str], env: Mapping[str, str] | None
) -> tuple[int, list[str]]:
    """Run StrykerJS in place under a config, its output copied as it runs.

    `selecting` is what narrows the config's own selection, and `env` the
    run's environment, None for this process's. Each progress line is
    copied with the free disk beside it (#2994).

    Returns:
        Its exit status and the last lines copied.

    """
    tail: deque[str] = deque(maxlen=TAIL)
    command = [
        STRYKER,
        *("run", config, "--inPlace"),
        *selecting,
        *ALWAYS,
        *("--reporters", "json,progress-append-only"),
    ]
    with subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        errors="replace",
        env=env,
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


def taken() -> object:
    """Read the report StrykerJS left, and remove it from the tree.

    Returns:
        The report, or None where it wrote none.

    Raises:
        findings.RefusedError: it is not readable JSON.

    """
    report = Path(REPORT)
    if not report.is_file():
        return None
    try:
        return decoded.load_json(report.read_bytes())
    except (OSError, decoded.UndecodableError) as err:
        raise findings.RefusedError(
            f"no readable report at {REPORT}: {err}", subject=LANGUAGE
        ) from err
    finally:
        report.unlink()


def mutated(
    judging: Callable[[object], None],
    config: str,
    selecting: Iterable[str] = (),
    env: Mapping[str, str] | None = None,
) -> None:
    """Run StrykerJS as `stryker` does, and hand its report to `judging`.

    `judging` is given None for a run no test reached, which writes no
    report.

    Raises:
        ExceptionGroup: each tracked file StrykerJS left changed, then a
            run that judged nothing, or what `judging` refused; each a
            `findings.RefusedError`.

    """
    Path(REPORT).unlink(missing_ok=True)
    status, tail = stryker(config, selecting, env)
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
    else:
        try:
            judging(taken())
        except* findings.RefusedError as group:
            refused.append(group)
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
    """Say how many of the leg's runners a change needs (#3059, #3115).

    A list that cannot be shared out is `refusing`'s refusal.

    Returns:
        `count`, or 0 where the change adds no line to a file of the
        `mutate` list or the leg would skip.

    """
    if isinstance(adoption(), Skip):
        return 0
    lines = mutation_diff.added(base)
    with refusing():
        touching = population(ADOPTION, lines)
    return count if touching else 0


def weekly(k: int, n: int, summary_dir: str | None) -> None:
    """Judge every mutant dealt to this shard, under every test.

    A shard with none to judge runs nothing. The run's two files are kept
    out of the tree, and go however it ends.
    """
    with refusing():
        config = settings(ADOPTION)
        every = dict.fromkeys(population(ADOPTION), ())
        files = stryker_discover.discover(STRYKER, ADOPTION, every)
        listing = stryker_discover.read_listing(files)
        dealt = pieces(listing)[k - 1 :: n]
        running = dealt_config(config, dealt)
    mine = {mutant: listing[mutant] for piece in dealt for mutant in piece.mutants}
    live = live_places(mine)
    shard = f"{label(LANGUAGE)}: shard {k}/{n}"
    print(f"{shard}: {len(mine)} of {len(listing)} mutants")

    def judging(report: object) -> None:
        judge(mine, read_report(report, REPORT), k, n, summary_dir)

    if not live:
        print(f"{shard}: nothing to run")
        judging(None)
        return
    with tempfile.TemporaryDirectory() as scratch:
        written(scratch, ADOPTION, json.dumps(running))
        written(scratch, LIVE_FILE, json.dumps(live))
        env = os.environ | {LIVE: str(Path(scratch, LIVE_FILE))}
        mutated(judging, str(Path(scratch, ADOPTION)), env=env)


def result(files: object, report: object, left: list[str]) -> str:
    """Spell one gate runner's result: what `read_result` reads back.

    `files` and `report` are kept as StrykerJS wrote them, the report
    None for a run that wrote none, or that never started.

    Returns:
        The result, as JSON.

    """
    kept: dict[str, object] = {"listing": files, "report": report, "left": left}
    return json.dumps(kept)


class Listed(NamedTuple):
    """What the gate judges of a change, and the mutants it holds."""

    judged: Lines
    # Each range the cap leaves to the weekly run, as printed.
    left: list[str]
    # The mutants, as StrykerJS answered and as read.
    files: object
    listing: Listing


def listed(base: str) -> Listed:
    """List the mutants of the lines the gate judges of a change.

    A list that cannot be shared out is `refusing`'s refusal, and so is a
    listing StrykerJS does not give.

    Returns:
        The lines, cut at the cap, and their mutants.

    """
    lines = mutation_diff.added(base)
    with refusing():
        judged, rest = capped({
            path: lines[path] for path in population(ADOPTION, lines)
        })
        left = [name for path, runs in rest.items() for name in ranges(path, runs)]
        files = stryker_discover.discover(STRYKER, ADOPTION, judged)
        return Listed(judged, left, files, stryker_discover.read_listing(files))


def gate(k: int, n: int, results: str) -> None:
    """Run this shard of the tests on what the change adds, and keep the result.

    Every shard is handed the same lines and lists their mutants; each
    runs its own test files, and none of them judges (#2996).
    """
    base = mutation_diff.measured(LANGUAGE)
    shard = f"{label(LANGUAGE)}: shard {k}/{n}"
    with refusing():
        every = shard_runner.vitest_files(shard_runner.run_out([*VITEST]))
    mine = every[k - 1 :: n]
    print(f"{shard}: {len(mine)} of {len(every)} test files")
    judged, left, files, listing = listed(base)
    print(f"{shard}: {len(listing)} mutants listed")

    def keep(report: object) -> None:
        written(results, f"typescript-{k}-of-{n}.json", result(files, report, left))

    if listing and mine:
        tests = argument(dict.fromkeys(mine, ()))
        mutated(keep, ADOPTION, ["--mutate", argument(judged), "--testFiles", tests])
    else:
        print(f"{shard}: nothing to run")
        keep(None)


@dataclass(frozen=True)
class Result:
    """What one runner of the gate kept: its listing, its run and the cap's rest."""

    listing: Listing
    report: Report
    # Each range the cap left out, as printed.
    left: list[str]


def read_result(path: Path) -> Result:
    """Decode one runner's result.

    Returns:
        The result.

    Raises:
        findings.RefusedError: it does not read, naming its file.

    """
    try:
        kept = decoded.as_object(decoded.load_json(path.read_bytes()), "the result")
        left = decoded.as_array(kept.get("left"), "left")
        return Result(
            stryker_discover.read_listing(kept.get("listing")),
            read_report(kept.get("report"), path.name),
            [decoded.as_str(item, f"left[{index}]") for index, item in enumerate(left)],
        )
    except (OSError, decoded.UndecodableError) as err:
        raise findings.RefusedError(
            f"{path.name} is not a runner's result: {err}", subject=LANGUAGE
        ) from err


def leave(left: list[str]) -> None:
    """Name each range the cap left out, in the log and the run's summary."""
    said = [f"left to the weekly run: {item}" for item in left]
    for line in said:
        print(f"{label(LANGUAGE)}: {line}")
    page = os.environ.get("GITHUB_STEP_SUMMARY")
    if page:
        with Path(page).open("a") as out:
            out.writelines(f"- `{line}`\n" for line in said)


def gathered(directory: str) -> list[Result]:
    """Read every runner's result, and hold them to one whole run.

    Returns:
        The results, in the runners' order, at least one.

    Raises:
        findings.RefusedError: no runner wrote one.
        ExceptionGroup: each runner that wrote no result, and each whose
            listing is not the first's; each a `findings.RefusedError`.

    """
    names = [RESULT.fullmatch(path.name) for path in Path(directory).glob("*")]
    found = {(int(name[1]), int(name[2])): name[0] for name in names if name}
    if not found:
        raise findings.RefusedError(
            f"no runner wrote a result in {directory}", subject=LANGUAGE
        )
    every = [(k, n) for n in sorted({n for _, n in found}) for k in range(1, n + 1)]
    refused = [
        f"runner {k}/{n} wrote no result" for k, n in every if (k, n) not in found
    ]
    results = {
        f"{k}/{n}": read_result(Path(directory, found[k, n]))
        for k, n in every
        if (k, n) in found
    }
    (named, first), *others = results.items()
    refused += [
        f"runner {other} did not list the mutants runner {named} did"
        for other, result in others
        if (result.listing, result.left) != (first.listing, first.left)
    ]
    if refused:
        raise ExceptionGroup(
            label(LANGUAGE),
            [findings.RefusedError(line, subject=LANGUAGE) for line in refused],
        )
    return [*results.values()]


def judge_gate(directory: str) -> None:
    """Judge what the change adds, over every runner's result (#2996).

    What is unexplained is `conclude`'s refusal, and a runner's result
    that is missing or of another listing `gathered`'s: a share of the
    tests that is not there would read as survivors.
    """
    results = gathered(directory)
    leave(results[0].left)
    reports = [result.report for result in results]
    conclude(classify(results[0].listing, reports, whole=False))


def ready() -> Skip | None:
    """Hold the tree to what the leg needs, where the tree adopts it.

    Returns:
        The skip where it does not, else None.

    Raises:
        ExceptionGroup: each StrykerJS config the leg cannot read, then
            the tree's refusals, each a `findings.RefusedError`.

    """
    adopted = adoption()
    if isinstance(adopted, Skip):
        return adopted
    refused: list[findings.RefusedError | ExceptionGroup[findings.RefusedError]] = [
        *strays()
    ]
    try:
        held()
    except* findings.RefusedError as group:
        refused.append(group)
    if refused:
        raise ExceptionGroup(label(LANGUAGE), refused)
    return None


def count_mutants() -> int:
    """Count the mutants the gate judges, for the step's output (#3115).

    Where there are none, no verdict runs to name what the cap left out,
    so this does.

    Returns:
        0 when the count is written, or the leg skips.

    """
    skip = ready()
    if skip:
        return skipped(skip.why, subject=findings.leg(label(LANGUAGE)))
    found = listed(mutation_diff.measured(LANGUAGE))
    print(f"{label(LANGUAGE)}: {len(found.listing)} mutants listed")
    if not found.listing:
        leave(found.left)
    with Path(inputs.required("GITHUB_OUTPUT")).open("a") as out:
        out.write(f"mutants={len(found.listing)}\n")
    return 0


def run(*, gating: bool) -> int:
    """Run the leg on this shard, whole or in the gate.

    Returns:
        0 when every mutant of a weekly shard is explained, a gate
        shard's result is kept, or the leg skips.

    Raises:
        findings.RefusedError: the shard is malformed, or a gate shard is
            given nowhere to keep its result.

    """
    with refusing():
        k, n = shard_.parse(os.environ.get(SHARD, ""), SHARD) or (1, 1)
    summary_dir = os.environ.get(SUMMARY)
    skip = ready()
    if skip:
        summary(summary_dir, f"{k}/{n}\tskipped")
        return skipped(skip.why, subject=findings.leg(label(LANGUAGE)))
    if not gating:
        weekly(k, n, summary_dir)
    elif summary_dir:
        gate(k, n, summary_dir)
    else:
        raise findings.RefusedError(
            f"{SUMMARY} names no directory to keep this shard's result in",
            subject=LANGUAGE,
        )
    return 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None
    directory: str


def main(argv: list[str]) -> int:
    """Run the leg, or one of the steps around it.

    Returns:
        The leg's status, 0 for the disk, for a listing and for a verdict
        that refuses nothing; 2 for a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutants-typescript", description=__doc__.splitlines()[0]
    )
    modes = parser.add_subparsers(dest="mode")
    modes.add_parser(
        "listing", help="count the mutants the gate judges, for GITHUB_OUTPUT"
    )
    modes.add_parser("gate", help="run this shard's tests on what the change adds")
    verdict = modes.add_parser("verdict", help="judge every gate runner's result")
    verdict.add_argument("directory", help="where the runners' results are")
    modes.add_parser("disk", help="say what is on the disk")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.mode == "disk":
        disk()
        return 0
    if args.mode == "listing":
        return count_mutants()
    if args.mode == "verdict":
        judge_gate(args.directory)
        return 0
    return run(gating=args.mode == "gate")
