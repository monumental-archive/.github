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
record. One that hides no mutant is red (below).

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

Each is red by name, and so is an entry of `mutate` with a mutation range
(`file:1-5`): the leg takes whole files. The weekly run gives StrykerJS an
ignorer of its own (below), which excludes nothing: each mutant it leaves
out is another shard's, and one of the shard's own that is left out is red
by name.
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
GitHub's cap on any job, so the job's end is the limit: the gate's job
has a `timeout-minutes`, and a scheduled one has GitHub's six hours
(#3161).

A MUTANT'S LIMIT IS SCALED BY THE RUNNERS (#3154). It is StrykerJS's own,
`timeoutFactor` times what the mutant's tests took in the first run: under
a fixed one, a mutant whose tests take longer always reads as killed. That
first run has the machine to itself and the mutants do not, so the leg
states how many run at once, `--concurrency`, one for each CPU it may use,
and a `--timeoutFactor` of FACTOR for each. At StrykerJS's own 1.5 for any
number, a mutant whose failing test came late passed its limit before it
reached that test.

STRYKERJS LEADS A SESSION OF ITS OWN (belt/session.py, #3143, #3154),
ended with all it started. Every Node process it starts has a ceiling on
its heap, HEAP, through `NODE_OPTIONS`, after whatever the caller's holds:
Node ends a script at it by name, and StrykerJS starts the runner again.
Memory outside the heap (a `Buffer`) is under no such ceiling, so on Linux
the session has a cap on the memory it uses too (#3211, belt/limits.py's
`whole_session`; StrykerJS has no hook to start each runner through). At the
cap the kernel kills the process that holds the most, the runner of the
mutant that grew, and the others run on. StrykerJS reports that mutant as a
RuntimeError whose reason names the signal, `(SIGKILL)`. The kernel does not
say which process it killed, so the match is by signal: where the cap ended
anything in the run, such a mutant is one the cap killed (`read_outcome`),
and with nothing ended it was not judged.

THE CONFIG'S `mutate` LIST is StrykerJS's to read, and the leg reads no
pattern of it (#3724): `population` lists, and the belt's plugin
(belt/stryker_dealt.mjs, `comments`) notes each file StrykerJS reads. A
file with no mutant is in the notes and in no answer, and it can hold a
disable comment that hides nothing. The weekly run names no file, so the
listing is of the whole list, and one that names no file is red; the gate
names the files the change edits, and StrykerJS reads those of them that
are in the list. A file StrykerJS lists a mutant of and the plugin noted
nothing of is red by name. What counts is what is on disk: in a checkout,
the tracked files.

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
TOLD WHAT IS THE SHARD'S OWN, NOT WHAT TO SKIP, by the config's `dealt`
key: it ignores a node that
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

A DISABLE COMMENT THAT HIDES NO MUTANT IS RED (#3154), and StrykerJS says
which: it applies a comment to the node the comment leads and by the
mutator's name, so no rule of lines tells. Each file that may hold one is
listed whole, as written and again with one comment blanked; a comment is
stale when every mutant excluded as written is excluded still, for the
same reason. The belt's plugin (belt/stryker_dealt.mjs, `comments`) reads
the comments from StrykerJS's own parse, so the same words in a string are
none, and blanks one there: nothing on disk changes. One listing asks
about one comment of every file, so there are as many as the most comments
a file holds, and one more. Asked, and red by name:

- weekly, of the files that hold a disable comment, every `n`-th, apart
  from the pieces: a file whose code lost its last mutant is in none;
- in the gate, of each such file of the list that the change adds a line
  to or takes one from, by `listing`, or by the one runner where no
  listing runs before it.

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
(its listing, its report or null, whether the memory cap ended any of its
run, and what the line cap left out) and is red only when StrykerJS fails,
lists nothing that reads, or leaves the tree changed. `verdict` then judges
them all, in a job of its own, and is red by name where a shard of `n` wrote
no result or listed other mutants than the first.

HOW MUCH THE GATE JUDGES. The plan asks `runners` first (#3059): none
for a change that adds no line to a file of the list, unless it takes one
from a file that may hold a disable comment (#3154), and the repository's
count for any other (#3115). The gate judges the first CAP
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
shard that is cut off shows how far it got; its last 40 lines are
shown again on a non-zero exit. A lost runner keeps no log at all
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

- Killed, Timeout or ended by the memory cap (above) in any report: killed
  (the suite noticed, by failing, by hanging or by growing). One that is
  Killed in none is named after the summary, a timeout with StrykerJS's
  reason where it gives one (its own count of hits ended a loop) or the
  clock, and counted apart from those a test failed on (#3154);
- a status that judges nothing in any report (RuntimeError, Pending,
  anything unknown): not judged, and red, with the first line of the
  first reason such a report gives (of a RuntimeError, what the test
  runner failed on) or `no reason given` (#3209);
- Survived in any report: a survivor, with every test that ran on it;
- Ignored in the listing: excluded when it carries its reason.
  StrykerJS's own per-site mechanism puts the reason in `statusReason`;
  with no reason StrykerJS writes the literal `Ignored using a comment`
  (measured, 10.1.1), which is red as an exclusion without its reason;
- Ignored in a report and not in the listing: not judged, and red, since
  something other than its site left it out; the report's reason says
  what, and is printed the same way;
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
recorded` (#2638). Then the summary line, each mutant a limit ended, and
how many of the killed they are. Given MUTANTS_SUMMARY_DIR, a
weekly shard writes `typescript.tsv` there for the job that states the
totals, when everything was judged:
`k/n`, the counts, and `shard`, since the excluded count is of what this
shard was dealt. Every red is a `findings.RefusedError`, raised
together after the last check that can run (#2500, #2706); exit 1.

    belt mutants-typescript                judge every mutant of this shard
    belt mutants-typescript listing        count the mutants of the lines the
                                           gate judges, for GITHUB_OUTPUT,
                                           and ask about its comments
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
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO, TYPE_CHECKING, NamedTuple

from belt import (
    decoded,
    findings,
    inputs,
    job_summary,
    limits,
    mutation_diff,
    pinned,
    session,
    shard_runner,
    stryker_discover,
    tracked,
    typed_std,
    workflow_command,
)
from belt import shard as shard_
from belt.mutation_diff import beside, label
from belt.skipped import Skip, skipped
from belt.stryker_discover import Listing, Mutant, Selection, literal

if TYPE_CHECKING:
    from collections.abc import Callable, Container, Generator, Iterable

# A mutant the memory cap killed, in this leg's word: StrykerJS has none, and
# calls it a CRASHED one whose reason names the signal.
CAPPED = "ended by the memory cap"
CRASHED = "RuntimeError"
SIGNAL = "(SIGKILL)"
KILLED = frozenset({"Killed", "Timeout", CAPPED})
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
# any job, so what ends a slow one is the job: at the gate's own
# `timeout-minutes`, or on a schedule at GitHub's six hours (#3161).
ALWAYS = ("--allowEmpty", "--dryRunTimeoutMinutes", "360")
# The belt's plugins, and the name each goes by, which is the config's key
# for what it is told: one leaves out what is dealt to another shard, the
# other reads a file's disable comments and blanks one.
PLUGIN = Path(__file__).with_name("stryker_dealt.mjs")
DEALT = "dealt"
COMMENTS = "comments"
# A line the second logs, as StrykerJS writes one a plugin gives it (10.2.0).
NOTE = re.compile(rf"^\S+ \(\d+\) WARN {COMMENTS} (?P<note>.*)$", re.MULTILINE)
# The repository's own vitest, asked for its test files.
VITEST = ("node_modules/.bin/vitest", "list", "--filesOnly", "--json")
# One gate runner's result, by its shard: a matrix has 256 jobs at most, so
# neither number has a fourth digit.
RESULT = re.compile(r"typescript-(\d{1,3})-of-(\d{1,3})\.json")
# The most added lines the gate judges; the weekly run judges the rest.
CAP = 1000
# What every disable comment holds, by StrykerJS's own expression for one
# (10.2.0, `directive-bookkeeper.ts`). A string can hold it too, so it says
# only which files StrykerJS is asked about.
DISABLE = b"Stryker disable"
# StrykerJS's own spelling of a mutation range (`mutate-pattern-constants`,
# 10.1.1): `file:startLine[:startColumn]-endLine[:endColumn]`.
RANGE = re.compile(r"(.*?):((\d+)(?::(\d+))?-(\d+)(?::(\d+))?)$")
# How a line of its `progress-append-only` reporter starts (10.2.0).
PROGRESS = "Mutation testing "
# How much of StrykerJS's output a run that judged nothing shows again.
TAIL = 40
# How many times as long as its tests first took a mutant's may take, where
# it runs alone: StrykerJS's own `timeoutFactor` (10.2.0).
FACTOR = 1.5
# Node's ceiling on a process's heap, in MiB: the 2 GiB of belt/limits.py.
HEAP = "--max-old-space-size=2048"
# What is said of a mutant the clock ended, where StrykerJS gives no reason.
CLOCK = "its time limit ended it"
# What is said of a mutant that was not judged, where it gives none.
UNSAID = "no reason given"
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
    # Each killed one that no test failed on: the memory cap ended it, or a
    # limit on its time, with which.
    at_cap: list[str] = field(default_factory=list)
    timed_out: list[str] = field(default_factory=list)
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
    # Each entry of `mutate` that carries a mutation range.
    ranged: tuple[str, ...]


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
        ranged=tuple(filter(RANGE.match, mutate)) if decoded.is_strings(mutate) else (),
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


def refusals(lines: Iterable[str]) -> list[findings.RefusedError]:
    """Refuse each line as a finding of the leg's own.

    Returns:
        One refusal per line, in order.

    """
    return [findings.RefusedError(line, subject=LANGUAGE) for line in lines]


def check_config(path: str) -> None:
    """Refuse a config that excludes without a reason at the site.

    Raises:
        findings.RefusedError: the config is not readable JSON.
        ExceptionGroup: each refused or missing setting, then the
            remedy, then `incremental` and each entry of `mutate` with a
            range, each a `findings.RefusedError`.

    """
    try:
        config = read_config(decoded.json_file(Path(path)))
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"not readable JSON: {err}", subject=path) from err
    found = refused_settings(config)
    refused = refusals(f"{path} {line}" for line in found)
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
    if config is not None:
        refused += refusals(
            f"`mutate` entry '{entry}' carries a mutation range; the leg takes"
            " whole files"
            for entry in config.ranged
        )
    if refused:
        raise ExceptionGroup(path, refused)


EXTGLOB = re.compile(r"[?*+@!]\(")
# One character of a pattern, or a backslash and the character it escapes.
TOKEN = re.compile(r"\\.|.", re.DOTALL)


def braces(pattern: str) -> list[str] | None:
    r"""Expand a pattern's plain comma lists, `{ts,tsx}`.

    Every other brace, and every bracket, is read by minimatch in ways of
    its own, so a pattern that holds one is not expanded: a list inside a
    list, a range, a brace after a `$`, one with no pair or no comma, a
    class. `\{` and `\[` are the characters themselves.

    Returns:
        Every pattern the lists spell, in order, or None.

    """
    ways = [""]
    # The items of the list being read, where one is open.
    items: list[str] = []
    for token in TOKEN.finditer(pattern):
        part = typed_std.required(token)
        after_dollar = pattern[: token.start()].endswith("$")
        opens = part == "{" and not items and not after_dollar
        closes = part == "}" and len(items) > 1
        if opens:
            items = [""]
        elif closes:
            ways = [way + item for way in ways for item in items]
            items = []
        elif part in {"{", "}", "[", "]"}:
            return None
        elif items and part == ",":
            items.append("")
        elif items:
            items[-1] += part
        else:
            ways = [way + part for way in ways]
    return None if items else ways


def full_match_spelling(pattern: str) -> str:
    r"""Spell a pattern of no bare brace or bracket for `full_match`.

    `\x` becomes `x`, bracketed where `x` is `*`, `?` or `[`.

    Returns:
        The pattern `PurePosixPath.full_match` reads the same way.

    """

    def spelled(found: re.Match[str]) -> str:
        literal = typed_std.required(found, 1)
        return f"[{literal}]" if literal in "*?[" else literal

    return re.sub(r"\\(.)", spelled, pattern, flags=re.DOTALL)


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
        findings.RefusedError: an entry has a range, an extglob or a brace
            or bracket that is no plain comma list, or the list matches no
            file.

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
        ways = braces(glob)
        if ways is None:
            raise findings.RefusedError(
                f"`mutate` entry '{entry}' holds a brace or a bracket that is no"
                " plain comma list ({a,b}), which the leg cannot expand; a literal"
                " one takes a backslash"
            )
        globs = [relative(way, root) for way in ways]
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
    return decoded.as_object(decoded.json_file(Path(path)), path)


def tracked_population(path: str, among: Container[str] | None = None) -> list[str]:
    """Read the config and name the files its `mutate` list holds.

    Returns:
        The whole list, or the files of it that are among some.

    Raises:
        findings.RefusedError: the list cannot be expanded.

    """
    mutate = settings(path).get("mutate")
    if not decoded.is_strings(mutate):
        raise findings.RefusedError(f"{path} names no `mutate` list")
    every = expand(mutate, tracked.files(), Path.cwd().as_posix())
    return every if among is None else [file for file in every if file in among]


@contextlib.contextmanager
def refusing() -> Generator[None]:
    """Refuse a list or a file that cannot be read.

    The subject is the file where the refusal carries one, else the leg.

    Yields:
        Nothing: the reading of the list runs here.

    Raises:
        findings.RefusedError: what the reading could not do, in its words.

    """
    try:
        yield
    except (OSError, decoded.UnreadableError) as err:
        raise findings.RefusedError(str(err), subject=LANGUAGE) from err
    except findings.RefusedError as err:
        raise findings.RefusedError(str(err), subject=err.subject or LANGUAGE) from err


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


# Each file, by its absolute path, and the places of it a shard judges.
type Live = dict[str, list[dict[str, object]]]


def plugged(config: dict[str, object], name: str, told: object) -> dict[str, object]:
    """Give a config one of the belt's plugins, and what it is told.

    Returns:
        The config, every other key of the repository's kept.

    """
    appended = optional_array(config.get("appendPlugins"), "appendPlugins")
    return config | {
        "appendPlugins": [*appended, str(PLUGIN)],
        "ignorers": [name],
        name: told,
    }


def dealt_config(
    config: dict[str, object], dealt: list[Piece], live: Live
) -> dict[str, object]:
    """Write the config of a shard's run: the repository's, on what is dealt.

    Returns:
        The config, every key of the repository's kept but `mutate`.

    """
    ranges = [spelled(piece.place) for piece in dealt]
    return plugged(config, DEALT, live) | {"mutate": ranges}


def live_places(listing: Listing) -> Live:
    """Name where each mutant to judge is, as the plugin reads it.

    Returns:
        The places, each spelled as Babel spells a node's `loc`; none of
        a mutant its site excludes.

    """
    live: Live = {}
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
    # StrykerJS's own words for the status, where it gives any.
    reason: str | None = None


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
    mutant: dict[str, object], where: str, tests: dict[str, str], capped: int
) -> Outcome:
    """Decode what a run made of one mutant of its report.

    `capped` is 0 where the memory cap ended nothing of the run.

    Returns:
        Its status, or CAPPED where the cap killed it, each test of its
        `coveredBy` by name from `tests`, or `test <id>` where the report
        names no such test, and its `statusReason`.

    """
    covered = optional_array(mutant.get("coveredBy"), f"{where}.coveredBy")
    ids = [
        decoded.as_str(item, f"{where}.coveredBy[{index}]")
        for index, item in enumerate(covered)
    ]
    given = mutant.get("statusReason")
    reason = None if given is None else decoded.as_str(given, f"{where}.statusReason")
    status = decoded.as_str(mutant.get("status"), f"{where}.status")
    if capped and status == CRASHED and reason is not None and SIGNAL in reason:
        status = CAPPED
    return Outcome(
        status, tuple(tests.get(test, f"test {test}") for test in ids), reason
    )


def read_report(report: object, source: str, capped: int) -> Report:
    """Decode StrykerJS's JSON report, or the none of a run no test reached.

    `capped` is 0 where the memory cap ended nothing of the run.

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
            (mutant, read_outcome(value, where, tests, capped))
            for mutant, value, where in stryker_discover.mutants(document.get("files"))
        ]
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"StrykerJS's report could not be read: {err}", subject=source
        ) from err


def site(mutant: Mutant) -> str:
    """Spell a mutant's place and change for a reader.

    Returns:
        `file:line:column: Mutator: replacement`, the replacement's
        first line only.

    """
    first, _, _ = mutant.replacement.partition("\n")
    return (
        f"{mutant.path}:{mutant.line}:{mutant.column}:"
        f" {mutant.mutator}: {first.strip()}"
    )


def said(outcomes: list[Outcome], statuses: Container[str], otherwise: str) -> str:
    """Give StrykerJS's words for a mutant's outcomes of some statuses.

    Returns:
        The first line of the first reason one of them gives, else
        `otherwise`.

    """
    reasons = (one.reason for one in outcomes if one.status in statuses)
    return decoded.lines(next(filter(None, reasons), otherwise))[0]


def class_ended(verdict: Verdict, mutant: Mutant, outcomes: list[Outcome]) -> None:
    """Name a killed mutant no test failed on under the limit that ended it.

    It is `file:line:column mutator`; one the memory cap did not end has why
    after it: StrykerJS's reason where it gives one, for a loop its own count
    of hits ended, else CLOCK.
    """
    where = f"{mutant.path}:{mutant.line}:{mutant.column} {mutant.mutator}"
    if any(outcome.status == CAPPED for outcome in outcomes):
        verdict.at_cap.append(where)
    else:
        why = said(outcomes, {"Timeout"}, CLOCK)
        verdict.timed_out.append(f"{where}: {why}")


def class_mutant(
    verdict: Verdict, mutant: Mutant, reason: str | None, outcomes: list[Outcome]
) -> None:
    """Class one listed mutant into the verdict, by every run's outcome.

    One run that killed it is enough, since each run holds a share of the
    tests; a survivor keeps the tests of every run that ran against it.
    `reason` is the listing's: None where the site excludes nothing.
    """
    where = site(mutant)
    statuses = {outcome.status for outcome in outcomes}
    unjudged = statuses - JUDGED
    if statuses & KILLED:
        verdict.killed += 1
        if "Killed" not in statuses:
            class_ended(verdict, mutant, outcomes)
    elif unjudged:
        why = said(outcomes, unjudged, UNSAID)
        verdict.unjudged.append(f"{', '.join(sorted(unjudged))}: {where} — {why}")
    elif "Survived" in statuses:
        ran = {test for outcome in outcomes for test in outcome.tests}
        verdict.survived.append(Survivor(where, tuple(sorted(ran))))
    elif reason is not None:
        if reason.strip() in {"", NO_REASON}:
            verdict.red.append(f"excluded without a reason: {where}")
        else:
            verdict.excluded += 1
    elif "Ignored" in statuses:
        why = said(outcomes, {"Ignored"}, UNSAID)
        verdict.unjudged.append(f"Ignored, and no site excludes it: {where} — {why}")
    elif "CompileError" in statuses:
        verdict.not_viable += 1
    else:
        verdict.not_covered.append(where)


def classify(listing: Listing, reports: list[Report]) -> Verdict:
    """Class every mutant StrykerJS listed by what any number of runs made of it.

    A mutant a report holds and the listing does not is not judged: one
    of the two is not of the tree.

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
        class_mutant(verdict, mutant, listing[mutant], outcomes[mutant])
    return verdict


def conclude(verdict: Verdict) -> None:
    """Print the verdict, and refuse whatever is unexplained.

    Raises:
        ExceptionGroup: each mutant not judged, each red, then the
            remedy, each a `findings.RefusedError`; whenever anything is
            unexplained.

    """
    for survivor in verdict.survived:
        workflow_command.say(f"{label(LANGUAGE)}: survived: {survivor.where}")
        for test in survivor.tests or ("none recorded",):
            workflow_command.say(f"    tests ran: {test}")
    for where in verdict.not_covered:
        workflow_command.say(f"{label(LANGUAGE)}: not covered: {where}")
    workflow_command.say(
        f"{label(LANGUAGE)}: {verdict.total} mutants, {verdict.killed} killed,"
        f" {len(verdict.survived)} survived, {len(verdict.not_covered)} not covered,"
        f" {verdict.not_viable} not viable, {verdict.excluded} excluded"
    )
    for line in verdict.timed_out:
        workflow_command.say(f"{label(LANGUAGE)}: timed out: {line}")
    for line in verdict.at_cap:
        workflow_command.say(f"{label(LANGUAGE)}: {CAPPED}: {line}")
    at_limit = len(verdict.timed_out) + len(verdict.at_cap)
    workflow_command.say(
        f"{label(LANGUAGE)}: {at_limit} of the {verdict.killed} killed ended at a"
        f" limit, {len(verdict.at_cap)} of them the memory cap, with no test failed"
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
    raise ExceptionGroup(label(LANGUAGE), refusals(refused))


def judge(
    listing: Listing, report: Report, k: int, n: int, summary_dir: str | None
) -> None:
    """Judge a weekly shard's one run, its counts written where all was judged.

    `listing` is what the shard was dealt. The whole of the weekly run
    that lists no mutant mutated nothing, and is not judged; one shard of
    several may hold none (#2153). Another mutant its report holds is
    another shard's to judge where no test ran on it here, and is not
    judged where one did. What is unexplained is `conclude`'s refusal.
    """
    own = [(mutant, outcome) for mutant, outcome in report if mutant in listing]
    verdict = classify(listing, [own])
    if n == 1 and not listing:
        verdict.unjudged.append("the listing holds no mutant — nothing was mutated")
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
        workflow_command.say(f"not read: {err}")
    workflow_command.endgroup()


def disk() -> None:
    """Say what is on the disk: its free space, and what Docker holds (#2994)."""
    with reading("disk"):
        workflow_command.say(disk_free())
    if shutil.which("docker") is None:
        return
    for asked in (["docker", "system", "df", "-v"], ["docker", "ps", "--size"]):
        with reading(shlex.join(asked)):
            subprocess.run(asked, check=True)


def pace() -> list[str]:
    """Say how many mutants run at once, and how long each may take.

    StrykerJS scales a mutant's limit from the time its tests took in the
    first run, which has the machine to itself. N running at once can each
    take N times as long, so the factor grows with them (#3154).

    Returns:
        The arguments: a runner for each CPU the leg may use.

    """
    at_once = os.process_cpu_count() or 1
    factor = f"{FACTOR * at_once:g}"
    return ["--concurrency", str(at_once), "--timeoutFactor", factor]


def environment() -> dict[str, str]:
    """Hold every Node process StrykerJS starts to one heap ceiling (#3154).

    Returns:
        The leg's environment, HEAP last in its `NODE_OPTIONS`, where Node
        takes it over an earlier one.

    """
    given = os.environ.get("NODE_OPTIONS", "")
    return os.environ | {"NODE_OPTIONS": f"{given} {HEAP}".lstrip()}


def gained(output: IO[bytes]) -> Generator[bytes]:
    """Read each whole line a file has gained since the last read.

    A last line with no end to it is left for the next read: what writes
    the file is still writing it.

    Yields:
        Each line.

    """
    while (line := output.readline()).endswith(b"\n"):
        yield line
    output.seek(-len(line), os.SEEK_CUR)


def copied(line: bytes) -> str:
    """Copy a line of StrykerJS's to the log, a progress line with the disk.

    Returns:
        The line as copied, without its end.

    """
    said = line.decode(errors="replace").removesuffix("\n")
    if said.startswith(PROGRESS):
        said = f"{said}, {disk_free()}"
    workflow_command.say(said)
    return said


def stryker(config: str, selecting: Iterable[str]) -> tuple[int, list[str], int]:
    """Run StrykerJS in place under a config, its output copied as it runs.

    `selecting` is what narrows the config's own selection. Each progress
    line is copied with the free disk beside it (#2994). It leads a session
    of its own, ended with it (#3143), under one memory cap (#3211).

    Returns:
        Its exit status, the last lines copied, and 0 where the memory cap
        ended nothing of it (`limits.noted`).

    """
    tail: deque[str] = deque(maxlen=TAIL)
    command = [
        STRYKER,
        *("run", config, "--inPlace"),
        *selecting,
        *ALWAYS,
        *pace(),
        *("--reporters", "json,progress-append-only"),
    ]
    with (
        tempfile.TemporaryDirectory() as scratch,
        tempfile.NamedTemporaryFile() as output,
    ):
        cap = limits.whole_session(Path(scratch, limits.CAPPED))
        with session.started(
            command, environment(), Path.cwd(), cap, Path(output.name)
        ) as tool:
            while tool.running():
                tail.extend(map(copied, gained(output)))
                time.sleep(session.TICK)
            # It writes no more, so a last line with no end to it is whole.
            tail.extend(map(copied, output))
        return tool.process.returncode, list(tail), limits.noted(cap.capped)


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
    # StrykerJS and vitest start on the `node` first on PATH.
    refused += pinned.missing("node", pinned.toolchain)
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
    refused.extend(mutation_diff.uncommitted(LANGUAGE))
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
        return decoded.json_file(report)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"StrykerJS's report could not be read: {err}", subject=REPORT
        ) from err
    finally:
        report.unlink()


def mutated(
    judging: Callable[[object, int], None],
    config: str,
    selecting: Iterable[str] = (),
) -> None:
    """Run StrykerJS as `stryker` does, and hand its report to `judging`.

    `judging` is given None for a run no test reached, which writes no
    report, and 0 where the memory cap ended nothing of the run. What it
    refuses follows each tracked file StrykerJS left changed, in the one
    group `beside` raises.

    Raises:
        findings.RefusedError: the run judged nothing; in that group.

    """
    Path(REPORT).unlink(missing_ok=True)
    status, tail, capped = stryker(config, selecting)
    with beside(LANGUAGE, mutation_diff.unrestored(LANGUAGE, "StrykerJS")):
        if status != 0:
            raise findings.RefusedError(
                f"StrykerJS exited {status}{limits.blame(capped)}"
                " — nothing judged; its output:",
                [f"  {line}" for line in tail],
                subject=LANGUAGE,
            )
        judging(taken(), capped)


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


def holding(files: Iterable[str]) -> list[str]:
    """Name the files that may hold a disable comment, by their text.

    Returns:
        The files that hold its words, in the order given.

    """
    return [path for path in files if DISABLE in Path(path).read_bytes()]


class Population(NamedTuple):
    """The files of the `mutate` list StrykerJS read, and what they hold."""

    listing: Listing
    # Each file, sorted, a file with no mutant too, and the line of each of
    # its disable comments.
    comments: dict[str, list[int]]


def noted(log: str) -> dict[str, list[int]]:
    """Read what the plugin noted of each file StrykerJS read.

    Returns:
        Each file, sorted, and the line of each of its disable comments.

    """
    here = f"{Path.cwd().as_posix()}/"
    comments: dict[str, list[int]] = {}
    for found in NOTE.finditer(log):
        said = decoded.load_json(typed_std.required(found, "note").encode())
        note = decoded.as_object(said, "a plugin's note")
        name = decoded.as_str(note.get("path"), "a plugin's note's path")
        path = name.removeprefix(here)
        lines = decoded.as_array(note.get("lines"), f"what the plugin read of {path}")
        comments[path] = [
            decoded.as_int(line, f"a comment's line in {path}") for line in lines
        ]
    return dict(sorted(comments.items()))


def population(
    config: dict[str, object],
    among: Iterable[str] | None = None,
    blanked: dict[str, int] | None = None,
) -> Population:
    """List the files of the `mutate` list whole, or those of it among some.

    StrykerJS reads the list, and the plugin notes each file it reads. The
    plugin blanks one disable comment of each file `blanked` names, by its
    index in the file's own, in StrykerJS's parse alone: nothing on disk
    changes.

    Returns:
        The files, their mutants and their comments.

    Raises:
        findings.RefusedError: the list names no file, or the plugin noted
            nothing of a file StrykerJS lists a mutant of.

    """
    told = {str(Path.cwd() / path): index for path, index in (blanked or {}).items()}
    asked = None if among is None else dict.fromkeys(among, ())
    with tempfile.TemporaryDirectory() as scratch:
        written(scratch, ADOPTION, json.dumps(plugged(config, COMMENTS, told)))
        answer = stryker_discover.discover(STRYKER, str(Path(scratch, ADOPTION)), asked)
    listing = stryker_discover.read_listing(answer.files)
    comments = noted(answer.log)
    unread = sorted({mutant.path for mutant in listing} - comments.keys())
    if unread:
        raise findings.RefusedError(
            f"StrykerJS lists mutants of {unread[0]}, and the belt's plugin noted"
            " nothing of it"
        )
    if among is None and not comments:
        raise findings.RefusedError("`mutate` names no file StrykerJS reads")
    return Population(listing, comments)


def stale(files: Population) -> list[findings.RefusedError]:
    """Ask StrykerJS which disable comments of some files hide no mutant (#3154).

    A comment is stale when every mutant the file's comments exclude is
    excluded still, for the same reason, with that one blanked. One listing
    asks about one comment of every file.

    Returns:
        One refusal per stale comment, by file and line.

    """
    listing, comments = files
    excluded = {m: why for m, why in listing.items() if why is not None}
    found: list[tuple[str, int]] = []
    with refusing():
        config = settings(ADOPTION)
        for index in range(max(map(len, comments.values()), default=0)):
            blanked = {
                path: index for path, lines in comments.items() if index < len(lines)
            }
            without = population(config, blanked, blanked).listing
            changed = {m.path for m, _ in excluded.items() - without.items()}
            found += [
                (path, comments[path][index]) for path in blanked if path not in changed
            ]
    return refusals(
        f"{path}:{line}: removing this comment alone changes no mutant"
        for path, line in sorted(found)
    )


def runners(base: str, count: int) -> int:
    """Say how many of the leg's runners a change needs (#3059, #3115).

    A deleted line holds no mutant, and can leave a disable comment that
    hides none (#3154). A list that cannot be shared out is `refusing`'s
    refusal.

    Returns:
        `count`, or 0 where the leg would skip, or where the change adds
        no line to a file of the `mutate` list and takes none from one
        that may hold a disable comment.

    """
    if isinstance(adoption(), Skip):
        return 0
    lines = mutation_diff.edited(base)
    with refusing():
        touched = tracked_population(ADOPTION, lines)
        due = any(lines[path] for path in touched) or holding(touched)
    return count if due else 0


def weekly(k: int, n: int, summary_dir: str | None) -> None:
    """Judge every mutant dealt to this shard, under every test.

    A shard with none to judge runs nothing. The run's config is kept out
    of the tree, and goes however the run ends. The files that hold a
    disable comment are shared out by themselves: one with no mutant left
    is in no piece.
    """
    with refusing():
        config = settings(ADOPTION)
        listing, comments = population(config)
        holders = [path for path, lines in comments.items() if lines]
        asked = {path: comments[path] for path in holders[k - 1 :: n]}
        dealt = pieces(listing)[k - 1 :: n]
        mine = {mutant: listing[mutant] for piece in dealt for mutant in piece.mutants}
        live = live_places(mine)
        running = dealt_config(config, dealt, live)
    shard = f"{label(LANGUAGE)}: shard {k}/{n}"
    workflow_command.say(f"{shard}: {len(mine)} of {len(listing)} mutants")

    def judging(report: object, capped: int) -> None:
        judge(mine, read_report(report, REPORT, capped), k, n, summary_dir)

    with beside(LANGUAGE, stale(Population(listing, asked))):
        if not live:
            workflow_command.say(f"{shard}: nothing to run")
            judge(mine, [], k, n, summary_dir)
            return
        with tempfile.TemporaryDirectory() as scratch:
            written(scratch, ADOPTION, json.dumps(running))
            mutated(judging, str(Path(scratch, ADOPTION)))


def result(files: object, report: object, capped: int, left: list[str]) -> str:
    """Spell one gate runner's result: what `read_result` reads back.

    `files` and `report` are kept as StrykerJS wrote them, the report
    None for a run that wrote none, or that never started. `capped` is 0
    where the memory cap ended nothing of the run.

    Returns:
        The result, as JSON.

    """
    kept: dict[str, object] = {
        "listing": files,
        "report": report,
        "capped": capped,
        "left": left,
    }
    return json.dumps(kept)


class Listed(NamedTuple):
    """What the gate judges of a change, and the mutants it holds."""

    # The files of the `mutate` list the change edits, one it only takes
    # lines from too: a line gone can leave a disable comment that hides
    # nothing (#3154).
    touched: Population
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
        The files, their lines, cut at the cap, and the lines' mutants.

    """
    lines = mutation_diff.edited(base)
    with refusing():
        touched = population(settings(ADOPTION), lines)
        judged, rest = capped({
            path: runs for path, runs in lines.items() if path in touched.comments
        })
        left = [name for path, runs in rest.items() for name in ranges(path, runs)]
        files = stryker_discover.discover(STRYKER, ADOPTION, judged).files
        listing = stryker_discover.read_listing(files)
        return Listed(touched, judged, left, files, listing)


def gate(k: int, n: int, results: str) -> None:
    """Run this shard of the tests on what the change adds, and keep the result.

    Every shard is handed the same lines and lists their mutants; each
    runs its own test files, and none of them judges (#2996). A shard that
    is the only one asks about the disable comments too: where there are
    several, the listing before them did (#3154).
    """
    base = mutation_diff.measured(LANGUAGE)
    shard = f"{label(LANGUAGE)}: shard {k}/{n}"
    with refusing():
        every = shard_runner.vitest_files(shard_runner.run_out([*VITEST]))
    mine = every[k - 1 :: n]
    workflow_command.say(f"{shard}: {len(mine)} of {len(every)} test files")
    touched, judged, left, files, listing = listed(base)
    workflow_command.say(f"{shard}: {len(listing)} mutants listed")

    def keep(report: object, capped: int) -> None:
        text = result(files, report, capped, left)
        written(results, f"typescript-{k}-of-{n}.json", text)

    with beside(LANGUAGE, stale(touched) if n == 1 else []):
        if listing and mine:
            tests = argument(dict.fromkeys(mine, ()))
            selecting = ["--mutate", argument(judged), "--testFiles", tests]
            mutated(keep, ADOPTION, selecting)
        else:
            workflow_command.say(f"{shard}: nothing to run")
            keep(None, 0)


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
        kept = decoded.as_object(decoded.json_file(path), "the result")
        left = decoded.as_array(kept.get("left"), "left")
        capped = decoded.as_int(kept.get("capped"), "capped")
        return Result(
            stryker_discover.read_listing(kept.get("listing")),
            read_report(kept.get("report"), str(path), capped),
            [decoded.as_str(item, f"left[{index}]") for index, item in enumerate(left)],
        )
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"not a runner's result: {err}", subject=str(path)
        ) from err


def leave(left: list[str]) -> None:
    """Name each range the cap left out, in the log and the run's summary."""
    for lines in left:
        said = f"left to the weekly run: {lines}"
        workflow_command.say(f"{label(LANGUAGE)}: {said}")
        job_summary.item(f"`{said}`")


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
    named = {(int(name[1]), int(name[2])): name[0] for name in names if name}
    # A runner is one of its own count: any other name is none's result.
    found = {(k, n): name for (k, n), name in named.items() if 1 <= k <= n}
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
    (leading, first), *others = results.items()
    refused += [
        f"runner {other} did not list the mutants runner {leading} did"
        for other, result in others
        if (result.listing, result.left) != (first.listing, first.left)
    ]
    if refused:
        raise ExceptionGroup(label(LANGUAGE), refusals(refused))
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
    conclude(classify(results[0].listing, reports))


def ready() -> Skip | None:
    """Hold the tree to what the leg needs, where the tree adopts it.

    Each StrykerJS config the leg cannot read is refused, then what `held`
    refuses, in the one group `beside` raises.

    Returns:
        The skip where it does not, else None.

    """
    adopted = adoption()
    if isinstance(adopted, Skip):
        return adopted
    with beside(LANGUAGE, strays()):
        held()
    return None


def count_mutants() -> int:
    """Count the mutants the gate judges, for the step's output (#3115).

    Where there are none, no verdict runs to name what the cap left out,
    so this does. It asks about the change's disable comments too, since a
    change that strands one may hold no mutant (#3154).

    Returns:
        0 when the count is written, or the leg skips.

    Raises:
        ExceptionGroup: each stale comment, a `findings.RefusedError`.

    """
    skip = ready()
    if skip:
        return skipped(skip.why, subject=findings.leg(label(LANGUAGE)))
    base = mutation_diff.measured(LANGUAGE)
    found = listed(base)
    workflow_command.say(f"{label(LANGUAGE)}: {len(found.listing)} mutants listed")
    if not found.listing:
        leave(found.left)
    workflow_command.assign(
        Path(inputs.required("GITHUB_OUTPUT")), {"mutants": f"{len(found.listing)}"}
    )
    refused = stale(found.touched)
    if refused:
        raise ExceptionGroup(label(LANGUAGE), refused)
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
