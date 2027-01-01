"""The Rust mutation leg: would the suite fail? (#1355, #2191, #2977).

cargo-mutants changes the code one site at a time and runs the tests; a
mutant the tests still pass is a SURVIVOR, and a survivor is a named
line to fix.

THE MEASURE IS "NO UNEXPLAINED SURVIVOR", NEVER A SCORE (#1336). A
percentage can be bought by deleting hard code, and it lets the one
survivor in the code that matters hide in the average. So this is red
while any survivor stands. Its three outcomes, in order (#1981): delete
code it proves redundant, kill it with an assertion, or (the code must
stay and no input can tell) record it, at its site, as equivalent, with
a reason.

ADOPTION IS THE TOOL'S OWN CONFIG FILE. A repository adopts by tracking
`.cargo/mutants.toml`; without one this skips clean, by name. No list of
adopters lives in the belt, and no exclusion does either: an equivalent
mutant is a fact about one site in one repository.

THE RECORD OF AN EQUIVALENT MUTANT IS A COMMENT AT ITS SITE (#1987):

    // mutants:equivalent <mutation>: <reason>

trailing the mutant's line (code before the comment: its site is that
line), or alone on the line directly above it (its site is the next
line). `<mutation>` is cargo-mutants' own text for the mutant without
its ` in <function>` (`replace > with >=`, `delete -`), and the record
explains every mutant with that text at its site. It moves with the
code: the leg derives `^<path>:<site>:[0-9]+: <mutation>( in .*)?$` from
where the comment stands and passes it as `--exclude-re` to the
configured listings and the run, beside the config's own. A record is
red, by name, when it gives no mutation text or no reason (before
anything is built), when it is in no mutated file, and when its pattern
matches nothing in the `--no-config` listing (stale: the mutant is
gone, or the line has no such mutant).

EVERY CONFIG EXCLUSION CARRIES ITS REASON, AND NONE IS A SITE.
`exclude_re` is for rules that are not a site (the pgrx `tests::`
pattern). Each `exclude_re` (and `exclude_globs`) entry sits on its own
line under a `#` line that says why; one without is red by name, and so
is an `exclude_re` entry that pins a line and column: it goes stale as
soon as the code above it moves. The config is read as TEXT, line by
line, never with tomllib: the rule is about the comment above an entry,
and a TOML parser drops comments. `#[mutants::skip]` is refused: it puts
a dependency in shipped code. A comment is not one.

THE POPULATION IS EVERY WORKSPACE MEMBER, named one by one. Measured on
release-lab: a bare `cargo mutants` follows `default-members`, which
there leaves out the pgrx crate, an exclusion the repository never wrote
for this purpose. The members, and which are pgrx extensions, are
gate_surface.py's. The plain members are mutated in one workspace run,
compiled at the default major `pgrx_env.provision` names when the
workspace holds an extension (#1940), with every feature on. A pgrx
extension is mutated in a run of its own, under ONE major, the crate's
default (`default = ["pgNN"]`), with `pg_test` so its `#[pg_test]` suite
runs. Each run takes its own major's ICU headers and Postgres from
pgrx_env.py, in its own child's environment, so no run sees another's
(#1774, #1940). A crate that cannot be provisioned, or whose headers are not
pinned, is red by name and the leg still reports the rest.

EVERY RUN BUILDS INCREMENTALLY, wherever it runs (#2990). cargo-mutants
builds every mutant in one directory so that each rebuilds only what the
mutation reached. cargo 1.99 turned incremental compilation off by
default where `CI` is set, which suits a job that builds once; here it
rebuilds the crate whole for every mutant. Measured on iiif-server's
weekly run: 2 to 4 s a mutant on 1.97.1, 65 to 89 s on 1.100.1. So a run
is given belt/cargo_env.py's `INCREMENTAL`, over whatever the caller's
environment says. The listings compile nothing and take the caller's.

NO RUN BUILDS DEBUG INFORMATION (#3249), nor does what is built to class
the survivors; belt/cargo_env.py states it. A mutant is expected to fail its
tests, and nobody reads the symbols of one that does (cargo-mutants' book,
"Choosing a cargo profile"). Measured on iiif-server: 2 to 4 s of build a
mutant without, 4 to 14 s with. It is one setting weekly, in the gate and in
`build`, so the build that one saves is the one both start from.

WHERE IT BUILDS (#3158). On a runner, where `CI` is set, cargo-mutants
mutates the checkout itself (`--in-place`), in both uses below, so its
build starts from the `target` the job restored: measured on
iiif-server, 3 s before the first mutant, against 263 to 335 s from
nothing. In a copy of the tree the same entry is worth nothing (253 s):
the copy moves what cargo fingerprints. `build` makes that `target`, in a
job of the gate's on the push to the default branch, and judges nothing
(#3370). It starts cargo-mutants' own build command for each run the leg
would start, from the same packages, features and environment (`targets`). A
selection of packages is a build of its own: cargo-mutants builds only the
packages its mutants are in, and cargo compiles the dependencies of one
package otherwise than those of all. So the plain members are built each
alone and then all together. Measured on iiif-server, for mutants in one
crate: 2 s before the first from that, 143 s from all together alone, 203 s
from nothing. The checkout must hold no
uncommitted change to a tracked file before the first run. A run that
leaves one is red by name, beside what it judged, and nothing is built
after it, by a later run or to class a survivor: that would no longer be
the commit (#3374). Where `CI` is unset the tool works
in its own copy, and a clone's tree is never written.

ONE SHARD, NAMED ONCE. repo-mutants.yml's matrix runs the leg as one
shard, MUTANTS_SHARD=k/n (belt/shard.py, the one reader, #2199);
unset, the whole population, named 1/1. A shard takes every n-th
mutant (round-robin), as the Go and Python legs do, never
cargo-mutants' default contiguous slice: a slice is a run of whole
files, so one shard gets the slowest crate entire (edtf #107, run
44840394536: one slice was all edtf-core and took 16 minutes, another
six). Listing and run are both cut by these flags, or the plan would
name mutants the run never tests. cargo-mutants counts shards from 0,
so it is handed `k - 1`, here and nowhere else.

EXCLUDED IS THE WHOLE POPULATION'S, never a shard's: a shard is cut
from the list AFTER exclusion, so the configured and unconfigured lists
slice differently and a per-shard difference means nothing (it can go
negative). Every shard reports the same figure. Measured on
cargo-mutants 27.1.0: a shard with nothing in it exits 0 and writes no
outcomes.json, so nothing to run is said by name and nothing runs.

TWO USES, ONE VERDICT. `audit:mutants` judges every mutant, weekly. The
gate (`gate`, `test:rust-mutants`, #2977) judges the lines a change
touches, by cargo-mutants' own diff mode: the change as a git diff
(belt/mutation_diff.py) from its base (belt/queue_head.py's `base`),
handed as `--in-diff` to every listing the counts come from and to the
run. A survivor on a touched line is red whoever wrote the line. The
listing the records are held to stays the whole population's, so a
record is never called stale for sitting outside the diff. The gate's
plan asks `runners` first, and starts none for a change that touches no
Rust (#3059).

A MUTANT IS JUDGED BY WHAT THE GATE'S TEST JOB RUNS (#3217). For the plain
members that is nextest, a process a test, with every feature on: under
`cargo test`, the tool's default, every test is a thread of one process,
which tests that pass alone can fail together, and code behind a feature is
mutated and never built. nextest fails a package that has no test, and
cargo-mutants would read that as every mutant of it caught, so the run says
`--no-tests=pass` (measured, nextest 0.9.154). nextest runs no doc test, so
what it leaves is put to the doc tests in a second run of cargo-mutants, each
survivor by its whole name and in no shard; one they notice is killed. In the
gate that run is cut to the change's lines too (#3907): cargo-mutants 27.1.0
holds no deletion of a struct field to the names it is given, and holds every
mutant to a diff. That run mutates only the packages that have doc tests, as
cargo metadata's `doctest` says: `cargo test --doc` fails on a package with no
library, which would read as caught too (measured, cargo 1.97.1). An extension
keeps `cargo test`, as belt/pgrx_test.py runs its suite: its features name one
major each and cannot all be on.

One thing the test job does this leg's runs do not: they record no failing
case of a property test, and replay no committed one (RUN_ENV, #3374). Under
mutation a property fails on purpose, and proptest would write the case into
the repository, where the next mutant's tests replay it. It has one switch for
recording and replaying, so a case that has to hold is a test of its own.

THE SLOWEST TESTS START LAST (#3249). cargo-mutants runs every test of the
mutated package for each mutant, and nextest starts them by name. At the
first that fails it starts no more and waits for those running, so a mutant
waited for each slow test that had started before the one that catches it.
Now the unmutated run writes each test's place into `order.toml`, in the
run's directory of limits (belt/limited.py's `--order`), which nextest reads
as a tool's configuration, below the repository's own. The leg makes it
empty, since the unmutated run reads it too. Measured on iiif-server, 33
mutants: 45 to 67 s of test a mutant by name, 0 to 3 s with the slow ones
last. A quicker test that fails under a mutant is written there too, at
nextest's first place, so it starts before the rest for every mutant after it
(#3898): a package of thousands of quick tests made each mutant wait for all
those named before the one that catches it. nextest is not told to end the
tests still running: it kills them, and `belt limited` with them, which then
cleans up after neither (measured, 0.9.154; docs/tooling-verdicts.md). `cargo
test`, which judges an extension and runs the doc tests, takes no order.

THE GATE'S TIMEOUT IS FIXED (TIMEOUT), so a
verdict does not depend on how fast the runner ran the unmutated tests,
which is what cargo-mutants scales its own by. The unmutated run is
kept: 27.1.0 can skip it under a fixed timeout (`--baseline=skip`), and
then a suite that fails where the tool runs it reads as every mutant
caught. No other run stands for it, the gate's test job's included (#3466;
docs/tooling-verdicts.md).

EVERY MUTANT IS SAID AS IT IS JUDGED (#3175): a run carries `--caught
--unviable`, so a shard that is cut off shows how far it came. The
verdict is never read from those lines.

A MUTANT'S TESTS HAVE LIMITS A BUSY RUNNER CANNOT TRIP (#3173). A run is
started in a session of its own (belt/session.py), so what it leaves
behind is ended with it. The session has no memory cap: the compiler would
share it, and only a test program runs mutated code. Each test program is
started through `belt limited` instead, by cargo's own runner for the host,
under a cap on the memory it uses (#3211) and the CPU limit it learns from
the unmutated run, which is each program's first. A program is known by its
arguments too, since nextest starts one for each test (#3217). A doc test
learns no CPU time: rustdoc starts every one of a package as `rust_out`, with
no argument, so nothing tells one from another, and a shared record would
hold one to another's time. The doc tests' own run is held to the memory cap
and the tool's timeout. An extension's doc tests run in its one `cargo test`,
which does learn, so they share a record there. The kernel kills a program
that grows past the cap, and cargo-mutants reads a failed test. The runner
is handed to cargo as a list, in `--config`: cargo cuts
`CARGO_TARGET_<TRIPLE>_RUNNER` at every blank and reads no quoting, so a
path with a space in it cannot be said there (measured, cargo 1.97.1).
The tool's own timeout stays, the bound on a test that waits and uses no
CPU.

A SURVIVOR ON A LINE NO TEST RUNS IS `not covered` (#3175), as in the
other legs: its remedy is a test and not an assertion, and it is as red. The
weekly run alone says so (#3907): the other tools know it from the run they
made, where this leg has to build the workspace again and run every test once
more, and a pull request does not wait for a name that changes no verdict. In
the gate such a mutant is `survived`. Weekly, where a mutant survives the doc
tests too and its file was built, and only there, the workspace's tests are
run under coverage, as `belt measured` runs them (#1653), under the run's own
packages and features, in a build directory of the run's scratch, so no cache
keeps it. A line the report counts at zero was not run; a line it does not
name says nothing, and its survivor stays `survived`. So does a pgrx
extension's: the measurement leaves extensions out (#1656). No doc test is
measured (#3145), so a line that only one runs reads as not run, though it ran
there and the doc test did not notice.

A SURVIVOR IN A FILE THE BUILD DID NOT READ IS `not built here` (#3360), and
is not red: a mutant is judged where its code is built. cargo-mutants reads
the source, and makes mutants in a `#[cfg(windows)] mod` that nothing on
Linux compiles. The compiler says which files it read, in its dep-info, so no
list of such files is kept. It is asked first of every run with a survivor,
and alone in the gate, by compiling each plain crate as lint:rust does
(`checked`), in a build directory of the run's scratch: every target, so a
binary its manifest keeps from the tests is read, and a cargo-fuzz harness
under its own flags. A file any of those builds read is built. Such code is
held by the tests of its platform's row in `shards.toml`. An item of another
platform inside a file that is built stays a survivor, and red, and its
remedy is the shape: code only one platform builds is a module in a file of
its own, behind one `#[cfg(...)] mod`, holding only what that platform's API
forces there. What decides anything is in code every platform builds. A
check that fails, or that names no file, says nothing of what was built, and
the survivors stand. So do those a failed measurement was asked about.

NO RUNNER STARTS WITHOUT A MUTANT (#3175). In the gate one job lists
first, `listing`: it counts the mutants on the change's lines, which
compiles nothing, and names the shards to start. Each run above is dealt
from shard 1, so they stop at one for every 20 mutants of the largest run
(belt/mutation_diff.py's SLICE, #3249): each sets up and runs the unmutated
tests before its first mutant. A change with no mutant starts none, so the
listing holds the reasons, the skips and the records itself, a stale one too.

THE VERDICT: which exit statuses of `cargo mutants` mean "judged" (0, 2
survivors, 3 timeouts), the tally from each `outcomes.json` (a count it
does not state is red by name, never read as zero), the survivors from
`missed.txt`, and each site record held to the `--no-config` listings.
Prints each survivor (file:line:col: the mutation), one summary line
(mutants, killed, survived, not covered in the weekly run alone, not built
here, excluded) and what ended at a limit, of a run that judged nothing too:
an unmutated suite the memory cap ended says so there. Given
MUTANTS_SUMMARY_DIR, a shard that judged everything it was given writes its
counts to `rust.tsv` there for the job that states the totals across shards.

    belt mutants-rust      judge every mutant of this shard
    belt mutants-rust gate judge this shard of what the change touches
    belt mutants-rust listing <runners>
                           count what the change touches, and name the
                           shards to start, for GITHUB_OUTPUT
    belt mutants-rust build
                           make the build the runs start from, and judge
                           nothing
"""

import argparse
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    arguments,
    cargo_workspace,
    coverage_measure,
    coverage_merge,
    coverage_run,
    decoded,
    findings,
    gate_surface,
    lazy_tools,
    limits,
    measured,
    mutation_diff,
    pgrx_env,
    pinned,
    rust_task,
    session,
    shard,
    tracked,
    typed_std,
    workflow_command,
)
from belt.cargo_env import INCREMENTAL, NO_DEBUG
from belt.mutation_diff import beside, label
from belt.mutation_tools import CARGO_MUTANTS
from belt.no_repository import NO_REPOSITORY
from belt.skipped import Skip, skipped

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from belt.gate_surface import Crate

# The leg's language: the subject of its findings, as `label` names it.
LANGUAGE = "rust"
SHARD = "MUTANTS_SHARD"
ADOPTION = CARGO_MUTANTS.file
# The statuses that mean cargo-mutants judged every mutant it was given:
# 0 (all caught), 2 (survivors), 3 (timeouts). Anything else judged
# nothing; a red baseline is 4.
JUDGED = frozenset({0, 2, 3})
# The seconds one mutant's tests get in the gate, however fast the runner
# ran the unmutated ones (#2977). It is cargo-mutants' own figure for a run
# with nothing to scale from.
TIMEOUT = 300
# How cargo-mutants runs a plain package's tests (#3217): with nextest, to
# which a package that has none is no failure, since cargo-mutants would read
# one as every mutant caught; and, for what that leaves, its doc tests.
NEXTEST = ["--test-tool=nextest", "--cargo-test-arg=--no-tests=pass"]
DOC_TESTS = ["--cargo-test-arg=--doc"]
# What every run of cargo-mutants is given, and `build` for them, over the
# caller's and the repository's own: how it builds, and that proptest neither
# saves a failing case nor replays a saved one (its src/test_runner/config.rs,
# 1.12.0).
RUN_ENV = {
    **INCREMENTAL,
    **NO_DEBUG,
    **NO_REPOSITORY,
    "PROPTEST_DISABLE_FAILURE_PERSISTENCE": "1",
}
# Why a run was not started, once an earlier one left a tracked file changed.
NOT_STARTED = "not started — the tree is no longer the commit"
# The Rust files the leg reads for records and skips.
SOURCES = ("*.rs", ":!vendor/**")

# awk's [[:space:]] on one line: never a newline, always these.
SPACE = " \t\r\f\v"
KEY_LINE = re.compile(rf"^[{SPACE}]*(exclude_re|exclude_globs)[{SPACE}]*=")
OPENING = re.compile(rf"^[^=]*=[{SPACE}]*\[?")
QUOTED = re.compile(rf"^[{SPACE}]*[\"']")
CLOSING = re.compile(rf"^[{SPACE}]*\]")
CLOSED_AT_END = re.compile(rf"\][{SPACE}]*$")
COMMENT = re.compile(rf"^[{SPACE}]*#")
BLANK = re.compile(rf"^[{SPACE}]*$")
TRAILING_COMMA = re.compile(rf",[{SPACE}]*$")
# A position as cargo-mutants names a mutant by it: `:line:col:`.
POSITION = re.compile(r":[0-9]+:[0-9]+:")

# The record of an equivalent mutant, at its site (#1987).
MARK = "// mutants:equivalent"
SPELLING = f"{MARK} <mutation>: <reason>"
# What follows the mark: the mutation text, then a colon and blanks,
# then the reason.
SEPARATOR = re.compile(r":[ \t]+")
# A mutant's name in a listing: `path:line:col: mutation`. No file has a line
# of ten digits.
NAME = re.compile(r"^(?P<path>.+?):(?P<line>[0-9]{1,9}):[0-9]+: ")
# What Rust's `regex::escape` escapes: the pattern is cargo-mutants'.
META = frozenset("\\.+*?()|[]{}^$#&-~")
# The attribute that skips a mutant with nowhere to say why.
SKIP = "mutants::skip"
NO_SINGLE_MAJOR = (
    "a pgrx extension whose default features name no single pgNN"
    " — it is mutated under its default major"
)


def entry_text(line: str) -> str:
    """Spell a list entry as the message names it.

    Returns:
        The line without its indentation or its trailing comma.

    """
    return TRAILING_COMMA.sub("", line.lstrip())


@dataclass(frozen=True)
class Entry:
    """One entry of an exclusion list, as the config's text spells it."""

    number: int
    key: str
    # The entry as the message names it; an entry on the opening line is
    # named as such.
    text: str
    # Whether a `#` reason line stands above it.
    explained: bool


def entries(text: str) -> list[Entry]:
    """Find every exclusion entry, and whether a reason line is above it.

    An entry on the `key = [` line itself has nowhere to put one and is
    named as such. Blank lines between the reason and its entry are
    allowed; any other line ends the reason's reach.

    Returns:
        Each entry, in the file's order.

    """
    found: list[Entry] = []
    lines = enumerate(decoded.lines(text), start=1)
    for number, line in lines:
        match = KEY_LINE.match(line)
        if not match:
            continue
        key = typed_std.required(match, 1)
        if QUOTED.match(OPENING.sub("", line)):
            opening = "an entry on the opening line"
            found.append(Entry(number, key, opening, explained=False))
        if "]" in line:
            continue
        # The list's own lines, from the same iterator, to its end.
        reason = False
        for row, content in lines:
            if CLOSING.match(content):
                break
            if QUOTED.match(content):
                found.append(Entry(row, key, entry_text(content), explained=reason))
                if CLOSED_AT_END.search(content):
                    break
            if not BLANK.match(content):
                reason = COMMENT.match(content) is not None
    return found


def unexplained(text: str) -> list[tuple[int, str, str]]:
    """Find every exclusion entry with no `#` reason line above it.

    Returns:
        (line number, key, entry text) for each unexplained entry.

    """
    return [(e.number, e.key, e.text) for e in entries(text) if not e.explained]


def positions(text: str) -> list[tuple[int, str]]:
    """Find every `exclude_re` entry that pins a line and column (#1987).

    A position moves as soon as the code above it does, and the entry
    then points at nothing, or at another mutant: a site's mutant is
    recorded at its site. A rule that is not a site (`tests::`) stays.

    Returns:
        (line number, entry text) for each entry holding `:<n>:<n>:`.

    """
    return [
        (e.number, e.text)
        for e in entries(text)
        if e.key == "exclude_re" and POSITION.search(e.text)
    ]


def reasons() -> None:
    """Hold every exclusion to its reason line, and to naming no position.

    A config that is not there, or is not UTF-8, is `decoded`'s refusal.

    Raises:
        ExceptionGroup: a refusal for each entry with no reason, then
            each that pins a position.

    """
    text = decoded.text_file(Path(ADOPTION))
    refused = [
        findings.RefusedError(
            f"{ADOPTION}:{number}: {key} entry {entry} has no # reason line above it",
            [
                (
                    "an exclusion records a mutant the suite cannot kill;"
                    " say why, one # line above each entry"
                )
            ],
            subject=LANGUAGE,
        )
        for number, key, entry in unexplained(text)
    ]
    refused += [
        findings.RefusedError(
            f"{ADOPTION}:{number}: exclude_re entry {entry} pins a line and column",
            [
                (
                    "record the mutant at its site instead, on its line or"
                    f" the line above: {SPELLING}"
                )
            ],
            subject=LANGUAGE,
        )
        for number, entry in positions(text)
    ]
    if refused:
        raise ExceptionGroup("an exclusion is unexplained", refused)


def escape(text: str) -> str:
    """Escape text as Rust's `regex::escape` does.

    Returns:
        The text with each regex meta character behind a backslash.

    """
    return "".join(f"\\{c}" if c in META else c for c in text)


@dataclass(frozen=True)
class Record:
    """One `// mutants:equivalent` comment."""

    path: str
    line: int
    site: int
    mutation: str
    reason: str

    @property
    def spelled(self) -> str:
        """Its location and mark, as every message about it begins."""
        return f"{self.path}:{self.line}: {MARK}"

    @property
    def pattern(self) -> str:
        """The `--exclude-re` it stands for: its mutation, at its site."""
        return (
            f"^{escape(self.path)}:{self.site}:[0-9]+:"
            f" {escape(self.mutation)}( in .*)?$"
        )


def records_in(path: str, text: str) -> list[Record]:
    """Parse every `// mutants:equivalent` comment in one file's text.

    Returns:
        One record per comment, malformed ones included.

    """
    found = []
    for line, content in enumerate(decoded.lines(text), start=1):
        before, mark, after = content.partition(MARK)
        if not mark:
            continue
        said = after.strip()
        split = SEPARATOR.search(said)
        if split:
            mutation, reason = said[: split.start()], said[split.end() :]
        else:
            mutation, reason = said.removesuffix(":"), ""
        found.append(
            Record(
                path=path,
                line=line,
                site=line if before.strip() else line + 1,
                mutation=mutation.strip(),
                reason=reason.strip(),
            )
        )
    return found


def read_records() -> list[Record]:
    """Parse every record in a tracked Rust file outside `vendor/`.

    Returns:
        One record per comment, in the files' and lines' order.

    """
    return [
        record
        for path in tracked.files(*SOURCES)
        for record in records_in(path, decoded.text_file(Path(path)))
    ]


def skips() -> list[str]:
    """Find every `#[mutants::skip]` in a tracked Rust file outside `vendor/`.

    Returns:
        `path:line:text` for each line naming it.

    """
    return [
        f"{path}:{line}:{content}"
        for path in tracked.files(*SOURCES)
        for line, content in enumerate(
            decoded.lines(decoded.text_file(Path(path))), start=1
        )
        if SKIP in content
    ]


def malformed(records: Sequence[Record]) -> list[str]:
    """Hold every record to its form.

    Returns:
        One message per record that cannot explain anything.

    """
    found = []
    for r in records:
        if not r.mutation:
            found.append(f"{r.spelled} names no mutation")
        elif not r.reason:
            found.append(f"{r.spelled} {r.mutation} gives no reason")
    return found


def sound(found: Sequence[Record]) -> None:
    """Hold the site records to their form, each fault named.

    Raises:
        ExceptionGroup: a refusal for each record that is not well formed.

    """
    wrong = malformed(found)
    if wrong:
        raise ExceptionGroup(
            "a site record is malformed",
            [
                findings.RefusedError(
                    message,
                    [
                        (
                            f"{SPELLING} — the mutation is cargo-mutants' own text"
                            " for the mutant, without its ' in <function>'"
                        )
                    ],
                    subject=LANGUAGE,
                )
                for message in wrong
            ],
        )


def unmatched(found: Sequence[Record], names: Sequence[str]) -> list[str]:
    """Hold each record to a mutant the `--no-config` listings name.

    Returns:
        One message per record in no mutated file, or matching nothing.

    """
    population = {
        typed_std.required(match, "path") for match in map(NAME.match, names) if match
    }
    reds = []
    for r in found:
        if r.path not in population:
            reds.append(f"{r.spelled} {r.mutation} is in no mutated file")
        elif not any(re.search(r.pattern, name) for name in names):
            reds.append(
                f"{r.spelled} {r.mutation} is stale: no such mutant"
                f" at line {r.site} — delete it"
            )
    return reds


def mutant_names(listing: str) -> list[str]:
    """Read the mutants a `cargo mutants --list` printed, one a line.

    Returns:
        Each line with anything but whitespace on it.

    """
    return [line for line in decoded.lines(listing) if line.strip()]


@dataclass
class Plan:
    """One run's listings."""

    every: int
    listed: int
    here: int

    @property
    def excluded(self) -> int:
        """The whole population's exclusions: never a shard's."""
        return self.every - self.listed


COUNTS = ("total_mutants", "caught", "timeout", "missed")


def stated(outcomes: object) -> dict[str, int]:
    """Read the counts outcomes.json states.

    A count that is absent, null or not a whole number is not stated:
    reading one as zero would pass a check on nothing (#1486).

    Returns:
        Each of COUNTS the document states, by name; none when it is not
        an object.

    """
    found: dict[str, int] = {}
    if not decoded.is_object(outcomes):
        return found
    for key in COUNTS:
        value = outcomes.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            found[key] = value
    return found


def missing_counts(outcomes: object) -> list[str]:
    """Name the counts outcomes.json does not state.

    Returns:
        The missing fields, in COUNTS order; all of them when the
        document is not an object.

    """
    counts = stated(outcomes)
    return [key for key in COUNTS if key not in counts]


def tally(outcomes: dict[str, int]) -> tuple[int, int, int]:
    """Read cargo-mutants' counts, every one of which is stated.

    A timeout counts as killed: the suite noticed, by hanging, and
    cargo-mutants itself calls it no survivor.

    Returns:
        Mutants, killed, survived.

    """
    return (
        outcomes["total_mutants"],
        outcomes["caught"] + outcomes["timeout"],
        outcomes["missed"],
    )


@dataclass(frozen=True)
class Target:
    """What one cargo-mutants run mutates, and what it compiles under."""

    name: str
    # The flags that name its packages and their features.
    flags: list[str]
    env: Mapping[str, str]
    # Whether it is a pgrx extension, whose suite is `cargo test`'s and whose
    # lines no coverage here reads.
    pgrx: bool = False
    # The same flags for its packages that have doc tests: none for none.
    documented: list[str] = field(default_factory=list)
    # The plain crates it mutates: none for an extension's.
    crates: Sequence[Crate] = ()


@dataclass(frozen=True)
class Pass:
    """One start of cargo-mutants: its exit status, and what it wrote."""

    out: Path
    status: int

    @property
    def judged(self) -> bool:
        """Whether it judged every mutant it was given."""
        return self.status in JUDGED

    def named(self, outcome: str) -> list[str]:
        """Read the mutants the run lists under one outcome.

        cargo-mutants makes each list with its output directory.

        Returns:
            Their names, in the order they were judged.

        """
        return mutant_names(
            decoded.text_file(self.out / "mutants.out" / f"{outcome}.txt")
        )


@dataclass(frozen=True)
class Run:
    """One target's run: its listings' counts, and what it left."""

    target: Target
    plan: Plan
    # Every mutant the `--no-config` listing names.
    names: list[str]
    # Where its test programs' CPU times are kept, and what a limit ended:
    # the memory cap's file takes both passes', the CPU limit's the first's.
    limits: Path
    tests: Pass
    # The doc tests' pass over the survivors, where there was one.
    doc_tests: Pass | None = None

    @property
    def ended(self) -> int:
        """How many of its test programs' runs the CPU limit ended."""
        return limits.noted(self.limits / limits.ENDED)

    @property
    def capped(self) -> int:
        """How many of its test programs' runs the memory cap ended."""
        return limits.noted(self.limits / limits.CAPPED)


@dataclass(frozen=True)
class Listed:
    """A target nothing was run on: its listings alone."""

    plan: Plan
    # Every mutant the `--no-config` listing names.
    names: list[str]


@dataclass
class Verdict:
    """Every run's outcome, summed."""

    # Whether it is the gate's, which measures no survivor's line (#3907).
    gating: bool = False
    total: int = 0
    killed: int = 0
    survived: int = 0
    excluded: int = 0
    survivors: list[str] = field(default_factory=list)
    # The survivors on a line no test runs: the weekly run's alone.
    not_covered: list[str] = field(default_factory=list)
    # The mutants no test noticed in a file the build did not read: not
    # survivors, and in no count of them.
    not_built: list[str] = field(default_factory=list)
    # Why a run's survivors could not be classed: they stand.
    unmeasured: list[findings.RefusedError] = field(default_factory=list)
    # How many test runs the CPU limit ended, how many the memory cap did,
    # and each mutant cargo-mutants itself timed out.
    ended: int = 0
    capped: int = 0
    timed_out: list[str] = field(default_factory=list)
    runs: list[str] = field(default_factory=list)
    # Every mutant the `--no-config` listings name, in every run.
    names: list[str] = field(default_factory=list)
    # The site records that explain nothing.
    records: list[str] = field(default_factory=list)
    # A refusal for each tracked file a run in place left changed.
    left: list[findings.RefusedError] = field(default_factory=list)


# A blank rustc did not write inside a name: it escapes those.
BARE_BLANK = re.compile(r"(?<!\\) ")


def sources_read(folder: Path) -> set[Path]:
    r"""Read which files the compiler read, from a build's dep-info (#3360).

    rustc writes a `.d` file beside what it builds, in make's form, and in it
    a rule of its own for each file it read: the path, its blanks written
    `\ `, and a colon. Every other line that ends in a colon has a blank of
    its own: the rule of what was built, after its target, where the last
    file's name ends in one, and a variable the build read, after its `#`. A
    relative path is from the workspace root, the working directory. One no
    path can name is `decoded`'s refusal.

    Returns:
        Each file, resolved: none where the build left no dep-info.

    """
    return {
        decoded.as_path(
            line.removesuffix(":").replace("\\ ", " "), "a file the build read"
        ).resolve()
        for info in folder.rglob("*.d")
        for line in decoded.lines(decoded.text_file(info))
        if line.endswith(":") and BARE_BLANK.search(line) is None
    }


def succeeded(command: list[str], env: dict[str, str]) -> None:
    """Run a command to its end, its output the leg's own.

    Raises:
        findings.RefusedError: it failed, its own words above.

    """
    status = session.echoed(command, env)
    if status != 0:
        raise findings.RefusedError(
            f"{pinned.spelled(command)} exited {status}", subject=LANGUAGE
        )


def checked(crates: Sequence[Crate]) -> None:
    """Compile every target of each crate, as lint:rust compiles it (#3360).

    Into the directory CARGO_TARGET_DIR names, where the compiler leaves
    word of each file it read. `succeeded` refuses for one that does not
    compile.
    """
    for crate in crates:
        command = [
            pinned.toolchain("cargo"),
            "check",
            "-p",
            crate.spec,
            "--all-targets",
            rust_task.ALL_FEATURES,
            "--locked",
        ]
        succeeded(command, rust_task.built_as(crate))


def built(run: Run) -> set[Path]:
    """Ask the compiler which files it reads of one run's crates (#3360).

    Built under the run's own scratch, so no older build's dep-info is there.

    Returns:
        Each file, resolved.

    Raises:
        findings.RefusedError: no build says what it read; `succeeded`
            refuses for a crate that does not compile.

    """
    folder = run.tests.out / "built"
    with coverage_run.overriding({"CARGO_TARGET_DIR": str(folder)}):
        checked(run.target.crates)
    files = sources_read(folder)
    if not files:
        raise findings.RefusedError(
            f"{run.target.name}: cargo left no dep-info of the files it built",
            subject=LANGUAGE,
        )
    return files


def measure(run: Run) -> dict[str, dict[int, int]]:
    """Measure which lines the tests of one run's packages run (#1653).

    The tests run as the test leg's do, under `belt measured`'s
    environment and into its report, built under the run's own scratch.

    Returns:
        How often each line a source file's report names ran, by its path
        from the workspace root.

    Raises:
        findings.RefusedError: the tests wrote no measurement; `succeeded`
            refuses for tests that fail.

    """
    folder = run.tests.out / "coverage"
    folder.mkdir()
    env = {**run.target.env, **NO_DEBUG, **NO_REPOSITORY}
    command = [pinned.toolchain("cargo"), "nextest", "run", *run.target.flags]
    with coverage_run.overriding({"CARGO_TARGET_DIR": str(folder)}):
        measured.measure_rust(command, env, folder)
        succeeded(command, env)
        coverage_measure.rust_export(label(LANGUAGE), folder)
    export = folder / coverage_measure.MERGED
    if not export.is_file():
        raise findings.RefusedError(
            f"{pinned.spelled(command)} measured no Rust", subject=LANGUAGE
        )
    report_ = coverage_merge.read_lcov(decoded.text_file(export))
    return {source: lines for source, (lines, _) in report_.items()}


def sites(survivors: Sequence[str]) -> list[tuple[str, Path, int]]:
    """Find where each survivor stands.

    A file no path can name is `decoded`'s refusal.

    Returns:
        Each one's name, its file's path from the workspace root and its
        line, in order.

    """
    return [
        (
            at.string,
            decoded.as_path(typed_std.required(at, "path"), "a survivor's file"),
            int(typed_std.required(at, "line")),
        )
        for at in filter(None, map(NAME.match, survivors))
    ]


def exited(name: str, status: int) -> str:
    """Say that cargo-mutants judged nothing.

    Returns:
        The line, naming what it was run on.

    """
    return (
        f"{name}: cargo mutants exited {status}"
        " — nothing judged (a red baseline is exit 4)"
    )


def doc_tested(verdict: Verdict, run: Run, survivors: list[str]) -> list[str]:
    """Take from one run's survivors those its doc tests notice (#3217).

    Only a mutant the pass names as caught or timed out was noticed: one that
    does not build under the doc tests was never judged by them. The pass can
    name others: a config's `examine_re` adds to the names it is given, and
    cargo-mutants 27.1.0 holds no deletion of a struct field to them.

    Returns:
        The survivors left.

    """
    if run.doc_tests is None:
        return survivors
    if not run.doc_tests.judged:
        verdict.runs.append(
            exited(f"{run.target.name}'s doc tests", run.doc_tests.status)
        )
        return survivors
    timed_out = run.doc_tests.named("timeout")
    verdict.timed_out.extend(name for name in survivors if name in timed_out)
    noticed = {*run.doc_tests.named("caught"), *timed_out}
    return [name for name in survivors if name not in noticed]


def not_built(run: Run, survivors: list[str]) -> list[str]:
    """Find one run's survivors in a file the build did not read (#3360).

    Returns:
        Their names, in order.

    """
    workflow_command.say(
        f"{label(LANGUAGE)}: {run.target.name}: compiling every target, to see"
        f" which files are built, for {len(survivors)} survivors"
    )
    standing = sites(survivors)
    files = built(run)
    return [name for name, path, _ in standing if path.resolve() not in files]


def not_covered(run: Run, survivors: list[str]) -> list[str]:
    """Find one run's survivors on a line no test runs (#3175).

    Returns:
        Their names, in order.

    """
    workflow_command.say(
        f"{label(LANGUAGE)}: {run.target.name}: measuring which lines its tests"
        f" run, for {len(survivors)} survivors"
    )
    standing = sites(survivors)
    ran = measure(run)
    return [
        name for name, path, line in standing if ran.get(str(path), {}).get(line) == 0
    ]


def class_survivors(verdict: Verdict, run: Run, survivors: list[str]) -> None:
    """Add one run's survivors, each under what is known of its line.

    One in a file the build did not read is no survivor (#3360). Of those
    left, the weekly run alone tells apart the ones on a line no test runs
    (#3175, #3907). A question that fails is a finding, and takes no survivor
    away. None is asked of a tree a run left changed, which is no longer the
    commit (#3374).
    """
    unbuilt: list[str] = []
    uncovered: list[str] = []
    if survivors and not run.target.pgrx and not verdict.left:
        try:
            unbuilt = not_built(run, survivors)
            left = [name for name in survivors if name not in unbuilt]
            if left and not verdict.gating:
                uncovered = not_covered(run, left)
        except findings.RefusedError as refused:
            verdict.unmeasured.append(refused)
    verdict.survived -= len(unbuilt)
    verdict.not_built.extend(unbuilt)
    verdict.not_covered.extend(uncovered)
    verdict.survivors.extend(
        name for name in survivors if name not in {*unbuilt, *uncovered}
    )


def judge_run(verdict: Verdict, run: Run | Listed) -> None:
    """Add one cargo-mutants run to the verdict.

    What a limit ended counts whether or not the run judged anything: it can
    be why it did not (#3211).
    """
    verdict.excluded += run.plan.excluded
    verdict.names.extend(run.names)
    if isinstance(run, Listed):
        return
    verdict.ended += run.ended
    verdict.capped += run.capped
    if not run.tests.judged:
        verdict.runs.append(exited(run.target.name, run.tests.status))
        return
    outcomes = run.tests.out / "mutants.out" / "outcomes.json"
    if not outcomes.is_file():
        verdict.runs.append(f"{run.target.name}: cargo mutants wrote no outcomes.json")
        return
    try:
        document = decoded.json_file(outcomes)
    except decoded.UndecodableError as err:
        verdict.runs.append(f"{run.target.name}: outcomes.json: {err}")
        return
    missing = missing_counts(document)
    if missing:
        verdict.runs.extend(
            f"{run.target.name}: outcomes.json states no {key}" for key in missing
        )
        return
    total, killed, missed = tally(stated(document))
    verdict.timed_out.extend(run.tests.named("timeout"))
    survivors = run.tests.named("missed")
    left = doc_tested(verdict, run, survivors)
    noticed = len(survivors) - len(left)
    verdict.total += total
    verdict.killed += killed + noticed
    verdict.survived += missed - noticed
    class_survivors(verdict, run, left)


def judge(
    log: Sequence[Run | Listed | str],
    found: Sequence[Record],
    left: Sequence[findings.RefusedError] = (),
    *,
    gating: bool = False,
) -> Verdict:
    """Judge every run in the order it was made; then hold the records.

    A string in the log is a run the leg could not make, as said. `left` is
    what the last run left changed in the tree, and `gating` whether the
    runs are the gate's.

    Returns:
        The summed verdict.

    """
    verdict = Verdict(gating=gating, left=[*left])
    for entry in log:
        if isinstance(entry, str):
            verdict.runs.append(entry)
        else:
            judge_run(verdict, entry)
    verdict.records = unmatched(found, verdict.names)
    return verdict


def red(verdict: Verdict) -> bool:
    """Say whether the leg is red.

    Returns:
        True for any survivor, any run that judged nothing, or any
        record that explains nothing.

    """
    return bool(verdict.survived or verdict.runs or verdict.records)


def summary(row: str) -> None:
    """Write the shard's row for the totals job, where it reads one."""
    folder = os.environ.get("MUTANTS_SUMMARY_DIR")
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "rust.tsv").write_text(f"{row}\n")


def at_limits(verdict: Verdict) -> None:
    """Say what of the mutants' tests ended at a limit (#3173, #3211).

    Each mutant cargo-mutants names as timed out, then how many test runs the
    CPU limit and the memory cap ended (belt/limits.py).
    """
    for mutant in verdict.timed_out:
        workflow_command.say(f"{label(LANGUAGE)}: timed out: {mutant}")
    workflow_command.say(
        f"{label(LANGUAGE)}: ended at a limit: {verdict.ended} test runs by the CPU"
        f" limit, {verdict.capped} by the memory cap,"
        f" {len(verdict.timed_out)} mutants by the tool's own timeout"
    )


def report(verdict: Verdict, named: tuple[int, int]) -> None:
    """Print the survivors, the runs that judged nothing and the summary.

    Only a shard that judged everything it was given writes `rust.tsv`:
    a red run (as opposed to red survivors or records) writes nothing,
    and the totals step names the shard that is missing.

    What it refuses is one group, which `beside` raises: each tracked file
    left changed, each run that judged nothing, each record that explains
    nothing and each question of the survivors that failed, then the verdict's
    own.

    Raises:
        findings.RefusedError: the leg is red; last in that group.

    """
    for survivor in verdict.survivors:
        workflow_command.say(f"{label(LANGUAGE)}: survived: {survivor}")
    for survivor in verdict.not_covered:
        workflow_command.say(
            f"{label(LANGUAGE)}: not covered: {survivor}"
            " — add a test that runs this line"
        )
    for mutant in verdict.not_built:
        workflow_command.say(f"{label(LANGUAGE)}: not built here: {mutant}")
    k, n = named
    scope = f" shard {k}/{n}:" if n > 1 else ""
    # Said where it was measured: a count of zero would say every line ran.
    uncovered = "" if verdict.gating else f" {len(verdict.not_covered)} not covered,"
    workflow_command.say(
        f"{label(LANGUAGE)}:{scope} {verdict.total} mutants, {verdict.killed} killed,"
        f" {verdict.survived - len(verdict.not_covered)} survived,{uncovered}"
        f" {len(verdict.not_built)} not built here, {verdict.excluded} excluded"
    )
    at_limits(verdict)
    if not verdict.runs:
        summary(
            f"{k}/{n}\t{verdict.total}\t{verdict.killed}"
            f"\t{verdict.survived}\t{verdict.excluded}\twhole"
        )
    unjudged = [
        findings.RefusedError(line, subject=LANGUAGE)
        for line in [*verdict.runs, *verdict.records]
    ]
    with beside(LANGUAGE, [*verdict.left, *unjudged, *verdict.unmeasured]):
        if red(verdict):
            raise findings.RefusedError(
                "red — delete code a survivor proves redundant, kill each"
                " survivor with an assertion, or record an equivalent"
                " mutant at its site",
                [f"on its line or the line above: {SPELLING}"],
                subject=LANGUAGE,
            )


def listing(flags: list[str], env: Mapping[str, str] | None = None) -> list[str]:
    """List the mutants cargo-mutants would run under `flags`.

    With no `env` it runs under this process's own. Names that are not UTF-8
    are `decoded`'s refusal.

    Returns:
        Each mutant's name.

    Raises:
        findings.RefusedError: cargo-mutants failed, its own words above.

    """
    argv = [pinned.toolchain("cargo"), "mutants", "--list", *flags]
    done = subprocess.run(argv, stdout=subprocess.PIPE, env=env)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"{pinned.spelled(argv)} exited {done.returncode}", subject=LANGUAGE
        )
    return mutant_names(decoded.load_text(done.stdout))


@dataclass(frozen=True)
class Judging:
    """What a use of the leg judges, as cargo-mutants' flags.

    Neither is given in the weekly run: every mutant, under the tool's
    own timeout.
    """

    # The flags that cut a listing or a run to a change's lines.
    selecting: list[str] = field(default_factory=list)
    # The flags of a run alone.
    limits: list[str] = field(default_factory=list)


def touched(scratch: Path) -> Judging:
    """Find what the gate judges: the lines the change touches.

    Returns:
        The change's diff, written into `scratch` for the tool to read,
        and the gate's timeout.

    """
    base = mutation_diff.measured(LANGUAGE)
    diff = Path(
        scratch,
        "change.diff",  # pragma: no mutate -- only cargo-mutants, handed the path, reads the name
    )
    diff.write_bytes(mutation_diff.patch(base))
    return Judging(["--in-diff", str(diff)], ["--timeout", str(TIMEOUT)])


def host() -> str:
    """Ask the compiler which platform it is, as cargo names it.

    An answer that is not UTF-8 is `decoded`'s refusal.

    Returns:
        The host's triple.

    Raises:
        findings.RefusedError: rustc failed, its own words above.

    """
    argv = [pinned.toolchain("rustc"), "--print", "host-tuple"]
    done = subprocess.run(argv, stdout=subprocess.PIPE)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"{pinned.spelled(argv)} exited {done.returncode}", subject=LANGUAGE
        )
    return decoded.load_text(done.stdout).strip()


def runner(starting: list[str]) -> str:
    """Spell the flag that starts each test program under its limits (#3173).

    `starting` is belt/limited.py's command, which the program follows.
    A list of strings is written alike in JSON and in TOML, which cargo reads.

    Returns:
        cargo-mutants' flag for an argument of every cargo it starts.

    """
    return f"--cargo-arg=--config=target.{host()}.runner={json.dumps(starting)}"


@dataclass
class Leg:
    """One shard's runs of cargo-mutants, and the log of them in order."""

    named: tuple[int, int]
    excludes: list[str]
    scratch: Path
    judging: Judging
    # Whether cargo-mutants mutates the checkout itself, not a copy.
    in_place: bool
    log: list[Run | Listed | str] = field(default_factory=list)
    # A refusal for each tracked file the last run left changed: no run starts
    # after one, since what it would build is no longer the commit (#3158).
    left: list[findings.RefusedError] = field(default_factory=list)

    @property
    def sharding(self) -> list[str]:
        """The flags that cut a listing or a run to this shard: none for 1/1."""
        k, n = self.named
        if n == 1:
            return []
        return ["--shard", f"{k - 1}/{n}", "--sharding", "round-robin"]

    @property
    def where(self) -> str:
        """The shard, as a run's lines name it: nothing for 1/1."""
        k, n = self.named
        return f", shard {k}/{n}" if n > 1 else ""

    def mutate(self, target: Target) -> None:
        """List one run's mutants, say what it mutates, and run it.

        The records' exclusions cut every listing but the `--no-config`
        ones: the whole population, which they are held against, and
        what is judged of it, which they are counted against.
        """
        name, flags, env = target.name, target.flags, target.env
        names = listing(["--no-config", *flags], env)
        selecting = self.judging.selecting
        every = len(names)
        if selecting:
            every = len(listing(["--no-config", *selecting, *flags], env))
        cut = [*selecting, *self.excludes, *flags]
        listed = len(listing(cut, env))
        here = listed
        if self.sharding:
            here = len(listing([*self.sharding, *cut], env))
        plan = Plan(every, listed, here)
        workflow_command.say(
            f"{label(LANGUAGE)}: mutating {name}{self.where}"
            f" ({plan.here} mutants, {plan.excluded} excluded)"
        )
        if plan.here == 0:
            workflow_command.say(
                f"{label(LANGUAGE)}: {name}{self.where}: no mutants in this shard,"
                " nothing to run"
            )
            self.log.append(Listed(plan, names))
            return
        if self.left:
            self.log += [Listed(plan, names), f"{name}: {NOT_STARTED}"]
            return
        self.log.append(self.judged(target, plan, names, cut))

    def judged(
        self, target: Target, plan: Plan, names: list[str], cut: list[str]
    ) -> Run:
        """Run a target's tests against each mutant, then its doc tests (#3217).

        The doc tests are asked about the survivors alone, and in no shard:
        the survivors are this shard's already. In the gate they are held to
        the change's lines too, since a name filter leaves in every deletion
        of a struct field (#3907). They learn no CPU time, since nothing tells
        one's program from another's. nextest alone takes an order for its
        tests, from a file that is there before it starts.

        Returns:
            The run.

        """
        out = self.scratch / target.name
        kept = out / "limits"
        kept.mkdir(parents=True)
        under = [*(["--in-place"] if self.in_place else []), *self.judging.limits]
        order: Path | None = None
        how: list[str] = []
        if not target.pgrx:
            order = kept / "order.toml"
            order.touch()
            how = [*NEXTEST, f"--cargo-test-arg=--tool-config-file=belt:{order}"]
        learning = runner(limits.each_program(kept, order))
        tests = self.started(
            target.env,
            out,
            [learning, *under, *how, *self.sharding, *cut],
        )
        missed = tests.named("missed") if tests.judged else []
        if not missed or not target.documented:
            return Run(target, plan, names, kept, tests)
        if self.left:
            self.log.append(f"{target.name}'s doc tests: {NOT_STARTED}")
            return Run(target, plan, names, kept, tests)
        workflow_command.say(
            f"{label(LANGUAGE)}: {target.name}{self.where}: running its doc tests"
            f" for {len(missed)} survivors"
        )
        only = [flag for each in missed for flag in ("--re", f"^{escape(each)}$")]
        doc_tests = self.started(
            target.env,
            out / "doc-tests",
            [
                runner(limits.each_capped(kept)),
                *under,
                *DOC_TESTS,
                *self.judging.selecting,
                *only,
                *target.documented,
            ],
        )
        return Run(target, plan, names, kept, tests, doc_tests)

    def started(self, env: Mapping[str, str], out: Path, flags: list[str]) -> Pass:
        """Run cargo-mutants once, under RUN_ENV, and hold the tree after it.

        Returns:
            Its status, and where it wrote.

        """
        status = session.echoed(
            [
                pinned.toolchain("cargo"),
                "mutants",
                "--output",
                str(out),
                "--caught",
                "--unviable",
                *flags,
            ],
            {**env, **RUN_ENV},
        )
        if self.in_place:
            self.left = mutation_diff.unrestored(LANGUAGE, "cargo-mutants")
        return Pass(out, status)


def at(major: str | None, env: Mapping[str, str]) -> dict[str, str]:
    """Take the environment one compile at `major` runs in.

    Returns:
        `env` with that major's variables; `env` itself for no major. A
        major that could not be provisioned is pgrx_env's refusal.

    """
    return {**env, **pgrx_env.compile_env(major, env)}


def pinned_icu(major: str, env: Mapping[str, str]) -> bool:
    """Check the SDK and `major`'s ICU headers before it compiles.

    Returns:
        True when they are there; False after the pin to add is said.

    """
    try:
        pgrx_env.check(major, env)
    except findings.RefusedError as refused:
        refused.write()
        return False
    return True


def package_flags(names: Sequence[str]) -> list[str]:
    """Name members of the workspace to cargo-mutants.

    Returns:
        The flags of a listing of them all.

    """
    return [flag for name in names for flag in ("--package", name)]


def plain_flags(names: Sequence[str]) -> list[str]:
    """Name plain members to cargo-mutants, every feature on (#3217).

    Returns:
        The flags of the run that mutates them: none for none.

    """
    return [*package_flags(names), "--all-features"] if names else []


def documented(document: dict[str, object], names: Sequence[str]) -> list[str]:
    """Find the members that have a library cargo runs doc tests of.

    `cargo test --doc` fails on a package that has none, which cargo-mutants
    would read as every mutant of it caught.

    Returns:
        Their names, in cargo's order.

    """
    packages = map(gate_surface.mapped, gate_surface.listed(document.get("packages")))
    return [
        name
        for package in packages
        if (name := gate_surface.string(package.get("name"))) in names
        and any(
            gate_surface.mapped(target).get("doctest") is True
            for target in gate_surface.listed(package.get("targets"))
        )
    ]


def extension_flags(name: str) -> list[str]:
    """Name one pgrx extension to cargo-mutants, with its Postgres tests.

    Returns:
        The flags of the run that mutates it.

    """
    return ["--package", name, "--features", "pg_test"]


def members(document: dict[str, object]) -> tuple[list[Crate], list[Crate]]:
    """Read the crates of the workspace that the leg mutates.

    Returns:
        The plain members, and the pgrx extensions.

    Raises:
        findings.RefusedError: there is none.

    """
    crates = gate_surface.surface(document)
    plain = [crate for crate in crates if crate.kind == "plain"]
    pgrx = [crate for crate in crates if crate.kind == "pgrx"]
    if not plain and not pgrx:
        raise findings.RefusedError(
            f"{ADOPTION} tracked but no crate in the workspace", subject=LANGUAGE
        )
    return plain, pgrx


def extensions(
    document: dict[str, object], pgrx: list[Crate], *, provisioned: bool
) -> Generator[Target | str]:
    """Name each extension's run, under its default major, with `pg_test`.

    Yields:
        The run, or why there is none: the extension names no single
        default major, could not be provisioned, or its headers are not
        pinned.

    Raises:
        findings.RefusedError: the metadata names no packages' defaults.

    """
    try:
        packages = pgrx_env.read_metadata(document)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"cargo metadata: {err}", subject=LANGUAGE) from err
    env = os.environ
    for name in (crate.name for crate in pgrx):
        major = pgrx_env.default_major(packages, name)
        digits = major.removeprefix("pg")
        if not major:
            yield f"{name}: {NO_SINGLE_MAJOR}"
        elif not provisioned:
            yield f"{name} at {major}: no Postgres could be provisioned"
        elif not pinned_icu(digits, env):
            yield f"{name} at {major}: no ICU headers for it are pinned (above)"
        else:
            workflow_command.say(
                f"{label(LANGUAGE)}: {name} is a pgrx extension,"
                f" mutated under its default major, {major}"
            )
            yield Target(
                f"{name}-{major}", extension_flags(name), at(digits, env), pgrx=True
            )


def targets(document: dict[str, object]) -> Generator[Target | str]:
    """Name the runs: the workspace's plain members', then each extension's.

    The plain members compile at the default major `provision` names,
    once, when the workspace holds an extension; a failed provisioning
    leaves no extension a run, and a missing pin none to the workspace.
    Each is named only when asked for, so its environment is made after the
    run before it has ended.

    Yields:
        Each run, or why there is none of a crate, as the leg's verdict
        names it.

    """
    plain, pgrx = members(document)
    env = os.environ
    default: str | None = None
    provisioned = True
    if pgrx:
        try:
            default = pgrx_env.provision(env)
        except findings.RefusedError as refused:
            refused.write()
            provisioned = False  # pragma: no mutate -- None reads as False
    if plain:
        if default is not None and not pinned_icu(default, env):
            yield f"workspace at pg{default}: no ICU headers for it are pinned (above)"
        else:
            names = [crate.name for crate in plain]
            yield Target(
                "workspace",
                plain_flags(names),
                at(default, env),
                documented=plain_flags(documented(document, names)),
                crates=plain,
            )
    if pgrx:
        yield from extensions(document, pgrx, provisioned=provisioned)


def tools() -> None:
    """Find cargo, and have cargo-mutants.

    Raises:
        findings.RefusedError: cargo-mutants cannot be had, with its remedy;
            a cargo the repository does not pin is belt/pinned.py's.

    """
    pinned.toolchain("cargo")
    try:
        lazy_tools.tool("cargo-mutants")
    except findings.RefusedError as refused:
        raise findings.RefusedError(
            str(refused), refused.detail, subject=LANGUAGE
        ) from refused


def excluding(found: Sequence[Record]) -> list[str]:
    """Hand the site records to cargo-mutants, as exclusions.

    Returns:
        The flags.

    """
    return [flag for r in found for flag in ("--exclude-re", r.pattern)]


def mutate_all(
    named: tuple[int, int], found: Sequence[Record], *, gating: bool
) -> Verdict:
    """Run every crate's mutants on this shard, and judge them.

    A step that cannot go on stops it with a refusal carrying its finding.

    Returns:
        The verdict, judged while the runs' outputs still exist.

    Raises:
        ExceptionGroup: on a runner, a refusal for each tracked file with
            an uncommitted change.

    """
    tools()
    in_place = bool(os.environ.get("CI"))
    if in_place and (refused := mutation_diff.uncommitted(LANGUAGE)):
        raise ExceptionGroup("the tree is not clean", refused)
    document = cargo_workspace.workspace()
    with tempfile.TemporaryDirectory() as scratch:
        where = Path(scratch)
        judging = touched(where) if gating else Judging()
        leg = Leg(named, excluding(found), where, judging, in_place)
        for target in targets(document):
            if isinstance(target, str):
                leg.log.append(target)
            else:
                leg.mutate(target)
        return judge(leg.log, found, leg.left, gating=gating)


def runners(base: str, count: int) -> int:
    """Say how many of the leg's runners a change needs (#3059).

    Returns:
        `count`, or 0 where the leg would skip or no Rust file changed.

    """
    if isinstance(CARGO_MUTANTS.adoption(), Skip):
        return 0
    touching = any(path.endswith(".rs") for path in mutation_diff.changed(base))
    return count if touching else 0


def held() -> list[Record]:
    """Hold every explanation in the tree to its form, before any listing.

    The config's reasons, the skips and the site records: cheap, and a
    malformed exclusion is red whatever a run would have found.

    Returns:
        The site records.

    Raises:
        findings.RefusedError: a `#[mutants::skip]` in the tree; each
            other refusal is raised where it is found.

    """
    reasons()
    marked = skips()
    if marked:
        raise findings.RefusedError(
            "#[mutants::skip] in the tree:",
            [
                *marked,
                f"record an equivalent mutant at its site instead: {SPELLING}",
            ],
            subject=LANGUAGE,
        )
    found = read_records()
    sound(found)
    return found


def count_mutants(most: int) -> int:
    """Count the mutants on the change's lines, and name the shards to start.

    `most` is how many runners the plan gives the leg. The records are held
    to every member's mutants here too, from one listing: a change with no
    mutant starts no runner to do it.

    Returns:
        0 when the step's outputs are written, or the leg skips.

    Raises:
        ExceptionGroup: a refusal for each record that explains nothing.

    """
    adopted = CARGO_MUTANTS.adoption()
    if isinstance(adopted, Skip):
        return skipped(adopted.why, subject=findings.leg(label(LANGUAGE)))
    found = held()
    tools()
    plain, pgrx = (
        [crate.name for crate in crates]
        for crates in members(cargo_workspace.workspace())
    )
    runs = [plain_flags(plain)] if plain else []
    runs += map(extension_flags, pgrx)
    names = listing(["--no-config", *package_flags([*plain, *pgrx])])
    with tempfile.TemporaryDirectory() as scratch:
        cut = [*touched(Path(scratch)).selecting, *excluding(found)]
        counts = [len(listing([*cut, *flags])) for flags in runs]
    if wrong := unmatched(found, names):
        raise ExceptionGroup(
            "a record explains nothing",
            [findings.RefusedError(line, subject=LANGUAGE) for line in wrong],
        )
    workflow_command.say(f"{label(LANGUAGE)}: {sum(counts)} mutants listed")
    mutation_diff.start(sum(counts), max(counts), most)
    return 0


def run(named: tuple[int, int], *, gating: bool) -> int:
    """Run the leg on this shard of the tree in the working directory.

    Returns:
        0 when nothing is unexplained or the leg skips.

    """
    k, n = named
    adopted = CARGO_MUTANTS.adoption()
    if isinstance(adopted, Skip):
        summary(f"{k}/{n}\tskipped")
        return skipped(adopted.why, subject=findings.leg(label(LANGUAGE)))
    report(mutate_all(named, held(), gating=gating), named)
    return 0


def builds(target: Target) -> list[list[str]]:
    """Spell the builds cargo-mutants can ask of cargo in one run (#3370).

    It builds only the packages its mutants are in, and each selection of
    them is a build of its own: every plain member alone, for a change in one
    crate, then all of them, from which any other selection is near.

    Returns:
        Each command, in the order that makes them.

    """
    if target.pgrx:
        return [[pinned.toolchain("cargo"), "test", "--no-run", *target.flags]]
    selections = [plain_flags([crate.name]) for crate in target.crates]
    if len(selections) > 1:
        selections.append(target.flags)
    return [
        [pinned.toolchain("cargo"), "nextest", "run", "--no-run", *flags]
        for flags in selections
    ]


def build() -> int:
    """Make the build the leg's runs start from, and judge nothing (#3370).

    Returns:
        0 when every build is made, or the leg skips.

    Raises:
        findings.RefusedError: a crate has no run; `succeeded` refuses for
            a build that fails. Nothing after either starts.

    """
    adopted = CARGO_MUTANTS.adoption()
    if isinstance(adopted, Skip):
        return skipped(adopted.why, subject=findings.leg(label(LANGUAGE)))
    for target in targets(cargo_workspace.workspace()):
        if isinstance(target, str):
            raise findings.RefusedError(target, subject=LANGUAGE)
        for command in builds(target):
            workflow_command.say(
                f"{label(LANGUAGE)}: building {target.name}: {pinned.spelled(command)}"
            )
            succeeded(command, {**target.env, **RUN_ENV})
    return 0


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None
    runners: int


def main(argv: list[str]) -> int:
    """Run the leg on the shard MUTANTS_SHARD names, or list or build for it.

    A red leg is refused where it is found, status 1.

    Returns:
        0 when green or skipped.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutants-rust", description="Run this shard's Rust mutants"
    )
    modes = parser.add_subparsers(dest="mode")
    modes.add_parser("gate", help="judge the lines the change touches")
    modes.add_parser(
        "listing", help="count the mutants the gate judges, for GITHUB_OUTPUT"
    ).add_argument(
        "runners", type=arguments.count, help="the most runners it may start"
    )
    modes.add_parser(
        "build", help="make the build the runs start from, and judge nothing"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.mode == "listing":
        return count_mutants(args.runners)
    if args.mode == "build":
        return build()
    named = shard.parse(os.environ.get(SHARD, ""), SHARD)
    return run(named or (1, 1), gating=args.mode == "gate")
