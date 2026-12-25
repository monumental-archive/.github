r"""The Go mutation leg: would the suite fail? (#1356, #2191, #2977).

gomu changes the code one site at a time and runs the package's tests
against each change; a mutant the tests still pass is a SURVIVOR, and a
survivor is a named line to fix.

THE MEASURE IS "NO UNEXPLAINED SURVIVOR", NEVER A SCORE (#1336). Red
while any survivor stands. Its three outcomes, in order (#1981): delete
code it proves redundant, kill it with an assertion, or (the code must
stay, and no input can tell or no test can run the line) record it, at
its site, as equivalent or as unreachable, with a reason.

ADOPTION IS THE TOOL'S OWN FILE. gomu has no config file; the one file
it reads is `.gomuignore`. A repository adopts by tracking one at its
root, and without it this skips clean, by name. It must hold NO
pattern: a pattern drops whole files from the run and from the count, a
denominator bought (#1336, "no number can be bought"). gomu finds the
nearest `.gomuignore` walking up from each file, so a pattern in ANY
tracked one is red, by name.

THE RECORD OF A MUTANT IS A COMMENT AT ITS SITE, under one of two marks:

    //mutants:equivalent <type> <column> <original> <written> <reason>
    //mutants:unreachable <type> <column> <original> <written> <reason>

either trailing the mutant's line (code before the comment: its site is
that line) or alone on a line above it. Records stack: every record in
the unbroken run of record-only lines directly above a line has that
line as its site, so a line takes as many as it has mutants to explain.
The leg names every mutant as `path:line:column type original ->
mutated`, and the record is that name with the arrow left out (#3130):
<type> is gomu's mutator name (`gomu run --list`), <column> the mutant's
column, <original> what it replaced and <written> what it wrote. Each
text is printed as one word that no other text shares, and the record
repeats it as it stands: a backslash is doubled, whitespace is its
escape (`\s` for a space, `\t`, `\n`, `\r`, any other `\uXXXX`), and an
empty text is `\0`. A record explains ONE survivor, the one it names,
and leaves every other on its line red (a guard's record, below, is the
one that explains more): gomu writes up to five mutants of one type on
one comparison, and one equivalent is no excuse for the rest. Nothing
less names one: in `a + b - c` both operators' mutants
stand where `a` does, and both write `*`.

THE MARK IS THE CLAIM (#3134). `equivalent` says no input can tell the
mutant from the code, and explains a survivor. `unreachable` says no
test can run the line, and explains a NOT COVERED one: an error return
after a call that cannot fail for the inputs this code gives it, the
reason saying which call and why. A guard that a seam, a failing writer
or a bad input can provoke takes a test. Records of both marks stack
together, and as a line is classed as a whole, every survivor on it
takes the same one, a guard's record aside. The mark is no coverage
exclusion: the coverage leg still counts the line as not run, and a test
that reaches it turns the record red.

A GUARD'S CLAIM IS WRITTEN ONCE, ON THE GUARD (#3155). The `if` over an
error return no test can run does run, so its condition forced to
`false` and its body emptied are survivors, and both follow from the one
fact that the branch is never taken. An `unreachable` record of that
condition's mutant (type `branch_condition`, written `false`, above the
`if`) states the fact and explains what follows from it, and only that:
the mutant it names, the `empty_block` at the body's opening brace, and
every NOT COVERED mutant inside the body's first block. The profile
gives both places: the block that holds the `if` ends at that brace, and
the body is the block that starts next. The match is by place and never
by line alone, since `} else {` ends one body and opens another. A blank
line or a branch in the body ends its first block, and what stands past
it takes its own record, on its own line, as does a line behind no such
guard (a `default:` arm). It is refused where the body ran, so a test
takes the branch, and where the condition holds a call or a receive, a
`(` or a `<-`: `false` removes that as well, which an untaken branch
does not explain. It is refused, too, where the source from the `if` to
the end of its block is more than an init and the condition: go ends the
block at the brace of a function literal in the init (measured on
go1.27.5), so the block that starts next is the literal's body. On an
`if` that did not itself run, the record explains its one mutant, like
any other.

A record is red, by name, when it gives no type, when the fields after
the type are not a column, an original and a written text, when it gives
no reason, when it is in no mutated file, and (in the shard that mutated
its file) when the mutant it names takes the other mark (untested is not
equivalent, and a mutant the leg does not report NOT COVERED is not
unreachable, save a guard's), when it names a guard whose branch a test
takes, whose condition holds a call or a receive, or whose body the
profile does not place, when only other mutants survive at its site,
each of which the message names, when another record already explains
its mutant, one in a guard's body included, or when nothing survives
there at all (stale: the mutant is now killed, or gone, or the line
below the records is blank or a comment, which holds no mutant). An edit
earlier in the line moves the column, and the record is red until its
reason is read again. The belt delivers the reader, never a record.

NOT COVERED IS ITS OWN VERDICT. gomu takes no coverage, so it runs a
mutant on a line no test executes and calls it SURVIVED. This leg takes
the shard's packages' own coverage profile first (`set` mode: gomu runs
only the package's own tests against its mutants, so the package's own
tests are the coverage that counts). The profile says which blocks of
statements ran and which did not, and a survivor's line is one of three
(#3135):

- in a block that ran: covered;
- in no block that ran and in one that did not: NOT COVERED, unless an
  `unreachable` record names it or claims the guard over it;
- in no block at all: the profile is silent, and the mutant is judged
  as gomu judged it, a survivor an `equivalent` record can explain.
  Whether a test runs the line is then held at review, with the
  record's reason.

Go writes no block for a `case` expression or a declaration. Probed on
go1.27.5 (2026-12-24), a tagless `switch` of guards and a tagged struct
under a test that takes every branch, 100.0% of statements: the blocks
are the `switch` line and each statement under a `case`, and neither a
`case` line nor the field's is in any, executed or not. Go writes a
profile whenever the tests pass, blocks or none, so a baseline that
leaves none ends the run: its want is not silence.

RESULTS ALIKE IN EVERY FIELD ARE ONE MUTANT. For `a && b && c` gomu
reports `&&` to `||` twice where `a` stands, and applies both to the
first operator it finds there. Such results count once: a survivor if
any of them survived, and killed only if all were.

Each mutant is classed by its result's `status`:

- KILLED and TIMED_OUT are killed: the suite noticed, by failing or by
  hanging;
- NOT_VIABLE is counted on its own and is never killed: gomu's compile
  check rejected the mutant, so no test was asked anything. It counts
  only when the error is the compiler's, naming a `.go` file and line;
  any other failure of the check (a shim, a missing toolchain) was not a
  judgement of the mutant, and is red as not judged;
- SURVIVED is explained by a record that names it under the mark its
  line takes, or by its guard's, or is NOT COVERED on a line whose block
  no test ran, or is a survivor;
- ERROR, or any other status, was not judged, and is red.

GOMU EXITS 0 WHATEVER HAPPENED (v0.3.0, outside --ci-mode), and it
SKIPS A FILE SILENTLY when generating or executing its mutants fails:
it prints "(error: ...)" or "(execution error: ...)" and carries on. So
the verdict is read from its JSON, never its exit status, and either
message is red. A file whose run exits non-zero, or writes no report,
is red by name, and the first failure's own output is shown once.

THE LOG SAYS WHERE THE SHARD IS (#3165), so one that is cancelled, or
whose runner is lost, leaves what it was on and how long each file took:
a line when the baseline ends, with its seconds; one when a file's run
starts, with its place in the shard and its mutants' limit; and one when
it ends, with its seconds and its report's results by status, or why it
has none. Each is flushed as it is written. They are the log's alone:
the counts are the report's own, results alike and all, and the verdict
is read from the reports after the last file.

NOTHING IS WRITTEN INTO THE TREE. gomu writes `.gomu_history.json` and
`mutation-report.json` to its working directory, so it runs from a
scratch directory with the file's absolute path; `--incremental=false`,
always, because an incremental run judges only what changed.

EVERY PROCESS HAS A MEMORY CEILING (#3164), CEILING: the baseline `go
test` and each `gomu run` start through `belt limited`
(belt/limited.py), and all they start inherits it. A mutant whose loop no
longer ends on its error grows until an allocation fails, its tests fail,
and it is killed; with no ceiling it takes the runner down. A suite that
honestly needs more fails the baseline, before any mutant.

A WORKER PER CPU, WHERE THE CEILING HOLDS: gomu judges as many mutants at
once as the leg has CPUs on Linux. Anywhere else no ceiling is enforced,
and workers would multiply what one runaway mutant takes, so the leg runs
one and says so. Four were running when a Mac ran out of memory (93 GB,
2026-11-17).

A MUTANT'S TESTS END THEMSELVES (#3164): each `gomu run` hands `go test`
the mutant's limit as `-timeout`, so the test binary panics at it and
exits, a failed test like any other. The limit is ten times the package's
own test time, times the workers, since each of N suites at once can take
N times as long. It is never under FLOOR in the weekly run and never under
belt/mutation_diff.py's TIMEOUT in the gate, so a slow package is given
longer, and none is refused. The baseline carries `-count=1`: a result
from go's cache prints `(cached)` and no time. gomu's own `--timeout` is
twice the limit, for a build that hangs before any test starts.

A MUTANT'S RUN STOPS AT ITS FIRST FAILING TEST (#3136): each file's
`gomu run` has `-failfast` after its `--`, and gomu hands what follows
`--` to `go test`. One failure decides a killed mutant, and `go test` runs the
rest of the package's tests whatever the first one said, so in a slow
package every killed mutant paid for them all. No verdict moves: `go
test` exits non-zero on the first failure as on the last, and a survivor
fails nothing and runs the whole suite.

WHAT A TOOL STARTED ENDS WITH IT (#3143). The baseline `go test` and
each `gomu run` lead a session of their own (`in_session`), and what the
leg ends is the session, not the process: a terminate signal to its
group when the tool returns, or when the leg itself is told to stop by a
terminate signal or an interrupt, and a kill to whatever is still there
after the grace. Nothing less holds the tree: when a mutant's timeout
ends, gomu kills the one `go` it started (v0.3.0,
`internal/execution/engine.go`, `exec.CommandContext`), and the test
binary `go` started, with whatever that started, lives on. The output is
read from a file once the session is over, never from a pipe: a process
the tool left behind holds a pipe open, and the leg would wait for that
process instead of ending it. A stopped leg exits 128 and the signal's
number, as a shell gives it.

THE REAL TOOLCHAIN, NEVER A SHIM: `$(go env GOROOT)/bin` goes first on
the PATH every child is given, and the leg refuses to run if `go`
resolves anywhere else. A shim that fails `go test` for a reason of its
own exits 1, and a mutation tool reads exit 1 as killed (measured on
gremlins and on gomu, #1356). gomu itself runs as its binary, never
mise's shim: a shim runs it under mise's own environment, which puts
the shims back ahead of the real toolchain, and every mutant read as
NOT_VIABLE (measured, #1356).

A GOMU BUILT WITH AN OLDER GO IS REFUSED: gomu reads export data with
the importer of the Go it was built with, so an older build cannot read
the newer toolchain's (the v0.3.0 release binary, built with Go
1.24.13, panicked on every import against Go 1.27). A gomu carrying no
readable build information is refused by name too. The belt builds it
with the repository's own go; a stale local binary or a cache restored
across a Go bump is refused here, by name. belt/go_toolchain.py is the
one reader of both, shared with the coverage leg's gobco (#2332).

GENERATED FILES ARE NOT MUTATED (gomu's own default; a survivor there
is fixed by the generator): Go's marker, before the package clause,
takes a file out of the population, so a record in one is in no
mutated file.

SHARDS: MUTANTS_SHARD=k/n, 1 <= k <= n (belt/shard.py, the one reader,
#2199) takes the k-th of every n packages in `go list` order, sorted.
EXCLUDED IS THE WHOLE POPULATION'S: the number of well-formed records of
either mark in mutated files, the same figure in every shard, because
the totals across shards take it once (`belt mutation-totals` refuses
shards that disagree). Given MUTANTS_SUMMARY_DIR, the leg writes its
counts to `go.tsv` there (creating it) for the job that states the
totals, when it judged everything it was given.

TWO USES, ONE VERDICT. `audit:mutants` judges every mutant, weekly. The
gate (`gate`, `test:go-mutants`, #2977) judges what a change touches, BY
FILE AND NOT BY LINE: gomu mutates the files it is named and has no way
to be named lines, so every mutant of a file the change touches is
judged, and a survivor anywhere in it is red whoever wrote it. The
files are belt/mutation_diff.py's `changed`; only their packages are
measured. A shard takes every n-th of those files, not of the packages,
so files of one slow package go to several runners. The gate's plan asks
`runners` first, and starts none for a change that touches no Go
(#3059).

    belt mutants-go      judge every mutant of this shard
    belt mutants-go gate judge this shard of the files a change touches
"""

import argparse
import enum
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, findings, go_toolchain, limited, mutation_diff, shard
from belt.go_toolchain import GoRefusedError, Toolchain, run_tool
from belt.mutation_diff import TIMEOUT, label
from belt.skipped import Skip, skipped
from belt.tracked import has, tracked
from belt.typed_std import group, required

if TYPE_CHECKING:
    from collections.abc import Generator

# The leg's language: the subject of its findings, as its label names it.
LANGUAGE = "go"
SHARD = "MUTANTS_SHARD"
ADOPTION = ".gomuignore"
GOMU = "go:github.com/sivchari/gomu/cmd/gomu"
EXIT_RED = 1


class Mark(enum.StrEnum):
    """What a record claims of the mutant it names, as it is written."""

    # No input can tell the mutant from the code.
    EQUIVALENT = "//mutants:equivalent"
    # No test can run the mutant's line.
    UNREACHABLE = "//mutants:unreachable"


# Why a record is refused on a mutant that takes the other mark. The
# second is said of any survivor the leg does not report NOT COVERED, so
# it does not claim that a test ran the line.
REFUSED = {
    Mark.EQUIVALENT: (
        "records a mutant no test runs — untested is not equivalent; add a"
        f" test, or where none can run the line, record it {Mark.UNREACHABLE}"
    ),
    Mark.UNREACHABLE: (
        "records a mutant the leg does not report NOT COVERED — kill it with"
        f" an assertion, or where no input can tell, record it {Mark.EQUIVALENT}"
    ),
}
# The mutant that names a guard, by its type and what it wrote: the
# condition of an `if` that is never true.
NEVER_TAKEN = ("branch_condition", "false")
# Why a record of a guard is refused where the `if` itself ran.
HOLDS_A_CALL = (
    "claims a branch whose condition holds a call or a receive, which `false`"
    " removes too — kill the mutant with an assertion, or where no input can"
    f" tell, record it {Mark.EQUIVALENT}"
)
UNPLACED = (
    "claims a branch the coverage profile does not place: more than an"
    " init and the condition stands between the `if` and the end of its block,"
    " a function literal or a comment — kill the mutant with an assertion, or"
    f" where no input can tell, record it {Mark.EQUIVALENT}"
)
TAKEN = (
    "claims a branch no test can take, and a test takes the branch — kill the"
    " mutant with an assertion, or where no input can tell, record it"
    f" {Mark.EQUIVALENT}"
)
FORM = (
    "//mutants:<equivalent|unreachable> <type> <column> <original> <written> <reason>"
)
# A line that holds a record: the code before it, its mark and its
# fields. The three fields that name a mutant of its type are read
# together or not at all.
RECORD = re.compile(
    rf"(?P<before>.*?)(?P<mark>{'|'.join(Mark)})\s*(?P<kind>\S*)"
    r"(?:\s+(?P<column>[0-9]+)\s+(?P<original>\S+)\s+(?P<written>\S+))?"
    r"\s*(?P<reason>.*?)\s*"
)
KILLED = frozenset({"KILLED", "TIMED_OUT"})
SKIPPED = ("(error:", "(execution error:")
# A compiler error names its place: `file.go:LINE:COL: message`.
COMPILER = re.compile(r"\.go:\d+:\d+: ")
# Go's generated-code marker, which must precede the package clause.
GENERATED = re.compile(r"^// Code generated .* DO NOT EDIT\.$")
# One block of a coverage profile: `file:start.col,end.col statements count`.
# The `mode:` line, and any other, is no block.
BLOCK = re.compile(
    r"(?P<file>.+):(?P<line>\d+)\.(?P<column>\d+)"
    r",(?P<end_line>\d+)\.(?P<end_column>\d+) \d+ (?P<count>\d+)"
)
# Every package: its import path, its directory, its files, tab-separated.
LISTING = (
    '{{.ImportPath}}{{"\\t"}}{{.Dir}}{{range .GoFiles}}{{"\\t"}}{{.}}{{end}}'
    '{{range .CgoFiles}}{{"\\t"}}{{.}}{{end}}'
)
# How a mutant's text is spelled as one word; any other whitespace is its
# code point.
ESCAPES = {"\\": r"\\", " ": r"\s", "\t": r"\t", "\n": r"\n", "\r": r"\r"}
# The least a mutant's limit is in the weekly run, in seconds, and the
# multiple of its package's own test time it is given beyond that.
FLOOR = 30
FACTOR = 10
# The most data each process of a session can hold, in bytes: 2 GiB. The
# largest honest one measured, go's linker, took 548 MB, and four workers
# at it are half of a 16 GiB runner (#3164).
CEILING = 2 << 30
# The lines of a failed gomu run's output shown once.
SHOWN = 40
# What tells the leg to stop.
STOPS = (signal.SIGTERM, signal.SIGINT)
# How often a session is looked at, in seconds, and how many looks it is
# given to end after a signal: two seconds, well inside the seven and a
# half a cancelled job's runner leaves between its interrupt and its
# terminate signal.
TICK = 0.05
GRACE = 40


def word(text: str) -> str:
    r"""Spell a mutant's text as one word that no other text shares.

    Returns:
        The text, a backslash doubled and whitespace escaped; `\0` for
        the empty text.

    """
    if not text:
        return r"\0"
    return "".join(
        ESCAPES.get(char, f"\\u{ord(char):04x}" if char.isspace() else char)
        for char in text
    )


class Name(NamedTuple):
    """What tells one mutant of a line from another, as a record spells it."""

    kind: str
    column: int
    original: str
    written: str

    @property
    def spelled(self) -> str:
        """The name as a record gives it: its fields, a space between."""
        return f"{self.kind} {self.column} {self.original} {self.written}"


class Place(NamedTuple):
    """One place in a file; places compare in the order they are read."""

    line: int
    column: int


@dataclass(frozen=True)
class Mutant:
    """One mutant as gomu's report names it."""

    # The absolute file, as gomu spells it.
    file: str
    line: int
    column: int
    kind: str
    original: str
    mutated: str

    @property
    def place(self) -> Place:
        """Where it stands in its file."""
        return Place(self.line, self.column)

    @property
    def name(self) -> Name:
        """The name a record gives it."""
        return Name(self.kind, self.column, word(self.original), word(self.mutated))

    @property
    def spelled(self) -> str:
        """Its place in its file and its change, as every message names it."""
        kind, column, original, written = self.name
        return f"{self.line}:{column} {kind} {original} -> {written}"


@dataclass
class Record:
    """One comment that records a mutant."""

    path: str
    line: int
    site: int
    mark: Mark
    kind: str
    # None where the fields after the type name no mutant.
    name: Name | None
    reason: str
    used: bool = False

    @property
    def sound(self) -> bool:
        """Whether it names a mutant and gives a reason."""
        return self.name is not None and bool(self.reason)

    @property
    def spelled(self) -> str:
        """Its location and mark, as every message about it begins."""
        return f"{self.path}:{self.line}: {self.mark}"


class Block(NamedTuple):
    """One block of the coverage profile: its extent, and whether it ran."""

    start: Place
    # The first place after it.
    end: Place
    ran: bool

    @property
    def lines(self) -> range:
        """Every line it holds a part of."""
        return range(self.start.line, self.end.line + 1)

    def holds(self, place: Place) -> bool:
        """Whether a place is in it.

        Returns:
            True from its start up to its end, the end left out.

        """
        return self.start <= place < self.end


@dataclass
class Survivor:
    """One mutant no test noticed, and whether a record explains it."""

    path: str
    mutant: Mutant
    # The mark a record that names it takes.
    takes: Mark
    explained: bool = False


class Guard(NamedTuple):
    """An `if`, as the profile places it."""

    condition: str
    # The source from the `if` to the brace.
    source: bytes
    # Its body's opening brace, where the block that holds the `if` ends.
    brace: Place
    # The body, up to its first blank line or branch.
    body: Block

    @property
    def refusal(self) -> str:
        """Why no record can claim its branch is never taken; "" where one can."""
        if "(" in self.condition or "<-" in self.condition:
            return HOLDS_A_CALL
        # go ends the block at the brace of a function literal in the init,
        # and the block after it is then the literal's.
        text = b"".join(self.source.split()).removeprefix(b"if")
        condition = b"".join(self.condition.encode().split())
        if text != condition and not text.endswith(b";" + condition):
            return UNPLACED
        return TAKEN if self.body.ran else ""

    def explains(self, survivor: Survivor) -> bool:
        """Whether a survivor in its file follows from a branch never taken.

        Returns:
            True for the body emptied, and for what no test runs in it.

        """
        place = survivor.mutant.place
        if survivor.takes is Mark.UNREACHABLE and self.body.holds(place):
            return True
        return survivor.mutant.kind == "empty_block" and place == self.brace


@dataclass
class Verdict:
    """What one shard found."""

    killed: int = 0
    not_viable: int = 0
    total: int = 0
    survivors: list[Survivor] = field(default_factory=list)
    red: list[str] = field(default_factory=list)
    unjudged: list[str] = field(default_factory=list)

    def unexplained(self, mark: Mark) -> list[str]:
        """List the survivors no record explains, of those that take a mark.

        Returns:
            Each one's file, place and change, in the order reported.

        """
        return [
            f"{s.path}:{s.mutant.spelled}"
            for s in self.survivors
            if s.takes is mark and not s.explained
        ]

    @property
    def survived(self) -> list[str]:
        """The unexplained survivors on lines not known to be unrun."""
        return self.unexplained(Mark.EQUIVALENT)

    @property
    def not_covered(self) -> list[str]:
        """The unexplained survivors on lines no test runs."""
        return self.unexplained(Mark.UNREACHABLE)

    @property
    def green(self) -> bool:
        """Whether nothing is unexplained."""
        return not (self.survived or self.not_covered or self.red or self.unjudged)

    def at_site(self, record: Record) -> dict[Name, Survivor]:
        """Find what survives at a record's site.

        Returns:
            Each survivor there, by the name a record gives it.

        """
        return {
            s.mutant.name: s
            for s in self.survivors
            if (s.path, s.mutant.line) == (record.path, record.site)
        }


@dataclass(frozen=True)
class Package:
    """One package `go list` names: its import path, directory and files."""

    path: str
    directory: str
    files: tuple[str, ...]


@dataclass
class Shard:
    """The population, this shard's share of it, its coverage and records."""

    root: str
    population: set[str]
    mine: set[str]
    blocks: dict[str, list[Block]]
    records: list[Record]


@dataclass(frozen=True)
class Result:
    """One mutant's result: its status and the check's error, if any."""

    mutant: Mutant
    status: str
    error: str


@dataclass(frozen=True)
class Report:
    """One of gomu's JSON reports: the mutants it counted, and each result."""

    counted: int
    results: tuple[Result, ...]


@dataclass
class Runs:
    """What the gomu runs left: each report, gomu's output, failed runs."""

    reports: list[tuple[str, bytes]] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    shown: bool = False
    # The baseline's coverage profile; empty where the shard has no
    # package, so no baseline ran and no mutant is judged.
    profile: str = ""


class Baseline(NamedTuple):
    """What the unmutated tests left: their output and coverage profile."""

    output: str
    profile: str


def read_result(item: object, where: str) -> Result:
    """Decode one entry of a report's `results`.

    Returns:
        The result; a missing or empty `error` reads as "".

    """
    result = decoded.as_object(item, where)
    mutant = decoded.as_object(result.get("mutant"), f"{where}.mutant")
    error = result.get("error")
    return Result(
        mutant=Mutant(
            file=decoded.as_str(mutant.get("filePath"), f"{where}.mutant.filePath"),
            line=decoded.as_int(mutant.get("line"), f"{where}.mutant.line"),
            column=decoded.as_int(mutant.get("column"), f"{where}.mutant.column"),
            kind=decoded.as_str(mutant.get("type"), f"{where}.mutant.type"),
            original=decoded.as_str(mutant.get("original"), f"{where}.mutant.original"),
            mutated=decoded.as_str(mutant.get("mutated"), f"{where}.mutant.mutated"),
        ),
        status=decoded.as_str(result.get("status"), f"{where}.status"),
        error=decoded.as_str(error, f"{where}.error") if error else "",
    )


def read_report(source: bytes) -> Report:
    """Decode one of gomu's JSON reports.

    A missing or empty `results` is none, and a missing `totalMutants`
    is 0, as gomu leaves them out; any field of another shape is refused
    by name, through `decoded`'s readers.

    Returns:
        The report.

    """
    data = decoded.as_object(decoded.load_json(source), "the report")
    results = decoded.as_array(data.get("results") or [], "results")
    return Report(
        counted=decoded.as_int(data.get("totalMutants", 0), "totalMutants"),
        results=tuple(
            read_result(item, f"results[{index}]") for index, item in enumerate(results)
        ),
    )


def relative(path: str, root: str) -> str:
    """Spell a path from the repository root.

    Returns:
        The path relative to `root`; the root itself is "".

    """
    if path == root:
        return ""
    return path.removeprefix(f"{root}/")


def named_in(record: re.Match[str]) -> Name | None:
    """Read the mutant a record's line names.

    Returns:
        The name, or None where the fields after the type are not one.

    """
    if group(record, "column") is None:
        return None
    return Name(
        required(record, "kind"),
        int(required(record, "column")),
        required(record, "original"),
        required(record, "written"),
    )


def records_in(path: str, text: str) -> list[Record]:
    """Parse every comment that records a mutant in one file's text.

    A record's site is its own line where code precedes it, else the
    first line below it that is not a record alone.

    Returns:
        One record per comment, malformed ones included.

    """
    found = []
    lines = text.splitlines()
    site = len(lines) + 1
    # From the last line up, so the line below a record is already read.
    for number, content in reversed(list(enumerate(lines, 1))):
        record = RECORD.fullmatch(content)
        if record is None or required(record, "before").strip():
            site = number
        if record is not None:
            found.append(
                Record(
                    path=path,
                    line=number,
                    site=site,
                    mark=Mark(required(record, "mark")),
                    kind=required(record, "kind"),
                    name=named_in(record),
                    reason=required(record, "reason"),
                )
            )
    return found[::-1]


def read_records(root: Path) -> list[Record]:
    """Parse every record in a tracked Go file outside `vendor/`.

    Returns:
        One record per comment, malformed ones included.

    """
    return [
        record
        for path in tracked("*.go", ":!vendor/**", root=root)
        for record in records_in(path, decoded.text_file(root / path))
    ]


def read_coverage(text: str, packages: dict[str, str]) -> dict[str, list[Block]]:
    """Read the profile's blocks, keyed by file from the root.

    `packages` maps an import path to its directory from the root; the
    profile names a file by its import path. A block with count 0 is one
    no test executed.

    Returns:
        File to its blocks, executed or not.

    """
    blocks: dict[str, list[Block]] = {}
    for entry in text.splitlines():
        block = BLOCK.fullmatch(entry)
        if block is None:
            continue
        package, _, base = required(block, "file").rpartition("/")
        directory = packages.get(package)
        if directory is None:
            continue
        path = f"{directory}/{base}" if directory else base
        start = Place(int(required(block, "line")), int(required(block, "column")))
        end = Place(
            int(required(block, "end_line")), int(required(block, "end_column"))
        )
        ran = int(required(block, "count")) > 0
        blocks.setdefault(path, []).append(Block(start, end, ran))
    return blocks


def not_run(blocks: list[Block], line: int) -> bool:
    """Whether one file's blocks say that no test ran a line.

    Returns:
        True where a block holds the line and none that holds it ran;
        False where one ran, and where none holds it, which says nothing.

    """
    return {block.ran for block in blocks if line in block.lines} == {False}


def patterns(root: Path) -> list[str]:
    """Read every pattern in a tracked `.gomuignore`, at any depth.

    Returns:
        `file:line: pattern` for each line that is neither blank nor a
        comment.

    """
    found = []
    for path in tracked(ADOPTION, f"*/{ADOPTION}", root=root):
        text = decoded.text_file(root / path)
        for number, line in enumerate(text.splitlines(), 1):
            bare = line.strip()
            if bare and not bare.startswith("#"):
                found.append(f"{path}:{number}: {line}")
    return found


def toolchain() -> Toolchain:
    """Find gomu and the real go, and refuse a gomu go cannot feed.

    Returns:
        The real go, the gomu binary, and the environment with the
        toolchain first.

    """
    return go_toolchain.toolchain("gomu", GOMU, f"{ADOPTION} is tracked")


def listing(root: Path, tools: Toolchain) -> list[Package]:
    """List every package, sorted so every shard cuts the same list.

    Returns:
        Each package with its directory and Go files.

    Raises:
        GoRefusedError: `go list` failed.

    """
    done = run_tool([tools.go, "list", "-f", LISTING, "./..."], tools.env, root)
    if done.returncode != 0:
        raise GoRefusedError(f"go list exited {done.returncode}")
    packages = []
    for line in sorted(done.stdout.splitlines()):
        fields = line.split("\t")
        packages.append(Package(fields[0], fields[1], tuple(fields[2:])))
    return packages


def generated(path: Path) -> bool:
    """Whether Go's generated-code marker precedes the package clause.

    Returns:
        True for a generated file.

    """
    for line in decoded.text_file(path).splitlines():
        if line.startswith("package "):
            return False
        if GENERATED.match(line):
            return True
    return False


def workers() -> int:
    """Say how many mutants gomu judges at once, and say why where it is one.

    Returns:
        The CPUs the leg may use where the memory ceiling is enforced;
        1 anywhere else.

    """
    if not limited.enforced():
        say(
            "one mutant at a time, with no memory ceiling:"
            f" {sys.platform} enforces none"
        )
        return 1
    return os.process_cpu_count() or 1


def limit(baseline: str, package: str, least: int, at_once: int) -> int:
    """Scale a mutant's limit from its package's own test time.

    Each of the suites running at once can take as many times as long.

    Returns:
        The limit in seconds, from the baseline run's `ok` line: FACTOR
        times the package's time, times the suites at once, and never
        under `least`.

    """
    for line in baseline.splitlines():
        match line.split():
            case ["ok", name, spent, *_] if name == package:
                try:
                    seconds = float(spent.removesuffix("s"))
                except ValueError:
                    return least
                return max(least, int(seconds * FACTOR * at_once) + 1)
    return least


@contextmanager
def stops_held() -> Generator[list[int]]:
    """Hold a stop back until the body is done, then exit for it.

    A handler that only takes note cannot cut into the body, so there is
    no moment at which a tool is started and nothing knows of it.

    Yields:
        The stops so far, each its signal's number.

    Raises:
        SystemExit: the leg was told to stop, with the status a shell
            gives a process the first signal ended.

    """
    stops: list[int] = []
    before = {
        number: signal.signal(number, lambda stop, _frame: stops.append(stop))
        for number in STOPS
    }
    try:
        yield stops
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    if stops:
        raise SystemExit(128 + stops[0])


def signalled(session: int, number: int) -> bool:
    """Send a signal to every process of a session's group; 0 only asks.

    Returns:
        Whether the group still holds a process.

    """
    try:
        os.killpg(session, number)
    except ProcessLookupError:
        return False
    except PermissionError:
        # macOS's answer where all that is left has exited and is not
        # reaped yet; Linux takes the signal.
        return True
    return True


def end(tool: subprocess.Popen[bytes]) -> None:
    """End a tool's session: a terminate signal, and a kill after the grace."""
    for number in (signal.SIGTERM, signal.SIGKILL):
        signalled(tool.pid, number)
        for _ in range(GRACE):
            # The tool is the leg's own to reap; what it left is init's.
            tool.poll()
            if not signalled(tool.pid, 0):
                return
            time.sleep(TICK)


def in_session(
    argv: list[str], env: dict[str, str], cwd: Path, data: int | None
) -> tuple[int, str]:
    """Run a tool as the leader of a new session, and end the session.

    It is ended when the tool returns, or when the leg is told to stop.
    `data` is the ceiling on what each of its processes can hold, in
    bytes, or None for none.

    Returns:
        The tool's exit status, and all its session wrote.

    """
    with tempfile.TemporaryFile("w+") as output:
        with stops_held() as stops:
            tool = subprocess.Popen(
                argv if data is None else limited.under(data, argv),
                stdout=output,
                stderr=subprocess.STDOUT,
                env=env,
                cwd=cwd,
                start_new_session=True,
            )
            while not stops and tool.poll() is None:
                time.sleep(TICK)
            end(tool)
        output.seek(0)
        return tool.returncode, output.read()


def baseline(
    tools: Toolchain, root: Path, scratch: Path, packages: list[str]
) -> Baseline:
    """Run the shard's packages' own tests once, for coverage and time.

    Returns:
        The run's output and its profile.

    Raises:
        GoRefusedError: the suite fails before any mutant, its output
            shown, or passes and leaves no profile, which go always
            writes: a line's silence is read from a profile, never from
            the want of one.

    """
    cover = scratch / "cover.out"
    status, output = in_session(
        [
            tools.go,
            "test",
            "-count=1",
            "-vet=off",
            "-covermode=set",
            f"-coverprofile={cover}",
            *packages,
        ],
        tools.env,
        root,
        CEILING,
    )
    if status != 0:
        sys.stderr.write(output)
        raise GoRefusedError(
            f"the suite fails before any mutant (go test exited {status})"
        )
    if not cover.is_file():
        raise GoRefusedError("go test passed and wrote no coverage profile")
    return Baseline(output, decoded.text_file(cover))


def mutate(
    tools: Toolchain, run: Path, file: str, seconds: int, at_once: int
) -> tuple[int, str]:
    """Run gomu on one file from its own scratch directory.

    A mutant's tests end themselves at its limit. gomu's own timeout is
    twice that, for a build that hangs before any test starts.

    Returns:
        gomu's exit status and its output.

    """
    return in_session(
        [
            tools.binary,
            "run",
            file,
            "--workers",
            str(at_once),
            "--timeout",
            str(2 * seconds),
            "--incremental=false",
            "--output",
            "json",
            "--fail-on-gate=false",
            "--",
            "-failfast",
            "-timeout",
            f"{seconds}s",
        ],
        tools.env,
        run,
        CEILING,
    )


def say(line: str) -> None:
    """Print one line of the leg's log, there from the moment it is said."""
    print(f"{label(LANGUAGE)}: {line}", flush=True)


def tally(source: bytes) -> str:
    """Count one report's results by status, as gomu wrote them.

    Returns:
        Each status and its count, or why the report cannot be read.

    """
    try:
        results = read_report(source).results
    except decoded.UndecodableError as err:
        return str(err)
    counts = Counter(result.status.lower().replace("_", " ") for result in results)
    said = ", ".join(f"{count} {status}" for status, count in sorted(counts.items()))
    return said or "no mutants"


def gather(runs: Runs, gomu: str, run: Path, name: str, done: tuple[int, str]) -> str:
    """Keep one file's run: its report, or why it has none.

    Returns:
        What the run came to: the report's counts, or why it has none.

    """
    status, output = done
    runs.log.append(output)
    report = run / "mutation-report.json"
    if status != 0:
        why = f"gomu exited {status}"
        if not runs.shown:
            # The first failure's own output, once: without it a run that
            # failed for every file says only "exited N" (#1356, stele's
            # first run: exit 2 on all 26 files of a shard).
            runs.shown = True
            print(
                f"{label(LANGUAGE)}: gomu ({gomu}) exited {status} on {name};"
                " its output:",
                file=sys.stderr,
            )
            for line in output.splitlines()[-SHOWN:]:
                print(f"    {line}", file=sys.stderr)
    elif report.is_file() and report.stat().st_size:
        source = report.read_bytes()
        runs.reports.append((f"{len(runs.log)}.json", source))
        return tally(source)
    else:
        why = "gomu wrote no report"
    runs.failed.append(f"{name}: {why}")
    return why


def between(source: bytes, start: Place, end: Place) -> bytes:
    """Cut a file's source from one place up to another.

    Go's columns count bytes, so the source is cut as bytes.

    Returns:
        The source, `end` left out.

    """
    lines = source.split(b"\n")[start.line - 1 : end.line]
    lines[-1] = lines[-1][: end.column - 1]
    lines[0] = lines[0][start.column - 1 :]
    return b"\n".join(lines)


def survivor(shard: Shard, path: str, mutant: Mutant) -> Survivor:
    """Class one SURVIVED mutant by what the profile says of its line.

    Returns:
        The survivor, which no record explains yet.

    """
    unrun = not_run(shard.blocks.get(path, []), mutant.line)
    return Survivor(path, mutant, Mark.UNREACHABLE if unrun else Mark.EQUIVALENT)


def guard_named(shard: Shard, record: Record, named: Survivor) -> Guard | None:
    """Find the guard an unreachable record claims is never taken.

    Returns:
        The guard; None where the record names no guard's mutant, where
        the `if` itself is not run, so the record is its one mutant's
        like any other, and where the profile is silent.

    """
    mutant = named.mutant
    if (record.mark, named.takes) != (Mark.UNREACHABLE, Mark.EQUIVALENT):
        return None
    if (mutant.kind, mutant.mutated) != NEVER_TAKEN:
        return None
    blocks = shard.blocks.get(record.path, [])
    # Blocks never overlap, so the body is the one that starts next.
    follow = [
        (body, own.end)
        for own in blocks
        if own.holds(mutant.place)
        for body in blocks
        if body > own
    ]
    if not follow:
        return None
    body, brace = min(follow)
    text = decoded.text_file(Path(shard.root, record.path)).encode()
    source = between(text, mutant.place, brace)
    return Guard(mutant.original, source, brace, body)


def explain(shard: Shard, verdict: Verdict) -> None:
    """Let each sound record explain its survivors, the guards' first.

    A guard's record explains what follows from its claim; every other
    explains the one mutant it names, under the mark that mutant takes.
    """
    named = [
        (r, s)
        for r in shard.records
        if r.sound
        for name, s in verdict.at_site(r).items()
        if name == r.name
    ]
    for r, s in named:
        guard = guard_named(shard, r, s)
        if guard is None or guard.refusal or s.explained:
            continue
        r.used = s.explained = True
        for other in verdict.survivors:
            if other.path == r.path and guard.explains(other):
                other.explained = True
    for r, s in named:
        if s.takes is r.mark and not s.explained:
            r.used = s.explained = True


def distinct(results: tuple[Result, ...]) -> list[Result]:
    """Keep one result of each mutant: gomu can run one change twice.

    Returns:
        Per mutant, a result that survived if any did, else one that was
        not killed if any was not, else a killed one.

    """
    kept: dict[Mutant, Result] = {}
    for result in results:
        held = kept.get(result.mutant)
        if held is None or held.status in KILLED or result.status == "SURVIVED":
            kept[result.mutant] = result
    return list(kept.values())


def class_report(shard: Shard, verdict: Verdict, name: str, source: bytes) -> None:
    """Class every result in one of gomu's JSON reports.

    A report that is not gomu's shape is not judged, by name.
    """
    try:
        data = read_report(source)
    except decoded.UndecodableError as err:
        verdict.unjudged.append(f"{name}: {err}")
        return
    results = data.results
    counted = data.counted
    if counted != len(results):
        verdict.unjudged.append(
            f"{name}: gomu counted {counted} mutants and reported {len(results)}"
        )
    for result in distinct(results):
        verdict.total += 1
        mutant = result.mutant
        path = relative(mutant.file, shard.root)
        site = f"{path}:{mutant.spelled}"
        status = result.status
        if status in KILLED:
            verdict.killed += 1
        elif status == "NOT_VIABLE" and COMPILER.search(result.error):
            verdict.not_viable += 1
        elif status == "NOT_VIABLE":
            reason = (result.error or "no error given").splitlines()[0]
            verdict.unjudged.append(f"NOT_VIABLE: {site} — not the compiler: {reason}")
        elif status == "SURVIVED":
            verdict.survivors.append(survivor(shard, path, mutant))
        else:
            verdict.unjudged.append(f"{status}: {site} — gomu did not judge it")


def malformed(shard: Shard) -> list[str]:
    """Hold every record to its form, in every shard alike.

    Returns:
        One message per record that cannot explain anything.

    """
    found = []
    for r in shard.records:
        if r.path not in shard.population:
            found.append(f"{r.spelled} is in no mutated file")
        elif not r.kind:
            found.append(f"{r.spelled} names no mutator")
        elif r.name is None:
            found.append(
                f"{r.spelled} {r.kind} names no mutant: write its column, what"
                " it replaced and what it wrote after its type"
            )
        elif not r.reason:
            found.append(f"{r.spelled} {r.kind} gives no reason")
    return found


def unmatched(shard: Shard, verdict: Verdict) -> list[str]:
    """Hold each sound record in this shard's files to its site.

    Returns:
        One message per record that explained nothing here.

    """
    found = []
    for r in shard.records:
        if r.used or r.name is None or not r.reason or r.path not in shard.mine:
            continue
        here = verdict.at_site(r)
        held = here.get(r.name)
        named = f"{r.spelled} {r.kind}"
        if held is not None and held.explained:
            found.append(
                f"{named} is stale: another record explains {r.name.spelled}"
                f" at line {r.site} — delete it"
            )
        elif held is not None:
            guard = guard_named(shard, r, held)
            found.append(f"{named} {guard.refusal if guard else REFUSED[r.mark]}")
        elif here:
            others = ", ".join(name.spelled for name in sorted(here))
            found.append(
                f"{named} names {r.name.spelled}, but what survives here is {others}"
            )
        else:
            found.append(
                f"{named} is stale: nothing survives at line {r.site} — delete it"
            )
    return found


def summary(row: str) -> None:
    """Write the shard's counts for the totals job, where it reads them."""
    folder = os.environ.get("MUTANTS_SUMMARY_DIR")
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "go.tsv").write_text(f"{row}\n")


def report(named: tuple[int, int], verdict: Verdict, excluded: int) -> None:
    """Print the survivors, the reds and the summary line; write go.tsv."""
    for site in verdict.survived:
        say(f"survived: {site}")
    for site in verdict.not_covered:
        say(f"not covered: {site}")
    for line in verdict.unjudged:
        findings.finding(LANGUAGE, f"not judged: {line}")
    for line in verdict.red:
        findings.finding(LANGUAGE, line)
    k, n = named
    scope = f"shard {k}/{n}: " if n > 1 else ""
    say(
        f"{scope}{verdict.total} mutants, {verdict.killed} killed,"
        f" {len(verdict.survived)} survived, {len(verdict.not_covered)} not covered,"
        f" {verdict.not_viable} not viable, {excluded} excluded"
    )
    if not verdict.unjudged:
        red = len(verdict.survived) + len(verdict.not_covered)
        summary(f"{k}/{n}\t{verdict.total}\t{verdict.killed}\t{red}\t{excluded}\twhole")
    if not verdict.green:
        findings.finding(
            LANGUAGE,
            "red — delete code a survivor proves redundant, kill each survivor"
            " with an assertion, add a test for each line no test runs, or"
            " record at its site a mutant no input can tell (equivalent) or no"
            f" test can reach (unreachable): {FORM}",
        )


def judge(shard_: Shard, runs: Runs, named: tuple[int, int]) -> int:
    """Class every report and record, and say what the shard found.

    Returns:
        0 when nothing is unexplained, 1 otherwise.

    """
    verdict = Verdict()
    verdict.unjudged.extend(
        line.strip()
        for output in runs.log
        for line in output.splitlines()
        if any(s in line for s in SKIPPED)
    )
    verdict.unjudged.extend(runs.failed)
    verdict.red.extend(malformed(shard_))
    for name, source in runs.reports:
        class_report(shard_, verdict, name, source)
    explain(shard_, verdict)
    verdict.red.extend(unmatched(shard_, verdict))
    excluded = sum(1 for r in shard_.records if r.sound and r.path in shard_.population)
    report(named, verdict, excluded)
    return 0 if verdict.green else EXIT_RED


@dataclass(frozen=True)
class Work:
    """What one shard mutates, and the population it is a share of."""

    # The packages the shard's files are in.
    mine: list[Package]
    # Every file gomu could mutate, from the root.
    population: set[str]
    # The shard's files: each one's import path, and the absolute file.
    files: list[tuple[str, str]]
    # The least a mutant's limit can be, in seconds.
    least: int


def touched() -> frozenset[str]:
    """Find what the gate judges: the files the change touches.

    Returns:
        The files.

    """
    return frozenset(mutation_diff.changed(mutation_diff.measured(LANGUAGE)))


def share(root: Path, every: list[Package], named: tuple[int, int]) -> Work:
    """Cut this shard's share of every package, as the weekly run judges.

    Returns:
        The shard's packages and all their files.

    """
    k, n = named
    mine = every[k - 1 :: n]
    return Work(mine, population(root, every), sources(mine), FLOOR)


def share_touched(root: Path, every: list[Package], named: tuple[int, int]) -> Work:
    """Cut this shard's share of what the gate judges.

    Returns:
        The shard's files the change touches, the packages they are in,
        and the gate's least limit.

    """
    judged = touched()
    k, n = named
    held = [(o, f) for o, f in sources(every) if relative(f, str(root)) in judged]
    files = held[k - 1 :: n]
    owners = {owner for owner, _ in files}
    mine = [p for p in every if p.path in owners]
    return Work(mine, population(root, every), files, TIMEOUT)


def sources(packages: list[Package]) -> list[tuple[str, str]]:
    """List the files gomu could mutate in some packages.

    Returns:
        Each file no generator wrote: its import path, and the file.

    """
    return [
        (p.path, f"{p.directory}/{f}")
        for p in packages
        for f in p.files
        if not generated(Path(p.directory, f))
    ]


def population(root: Path, every: list[Package]) -> set[str]:
    """Name every file gomu could mutate from the root.

    Returns:
        The files.

    """
    return {relative(file, str(root)) for _, file in sources(every)}


def mutate_shard(tools: Toolchain, root: Path, scratch: Path, work: Work) -> Runs:
    """Measure the shard's packages, then run gomu on each of its files.

    Returns:
        What the runs left.

    """
    runs = Runs()
    if not work.mine:
        return runs
    began = time.monotonic()
    seen = baseline(tools, root, scratch, [p.path for p in work.mine])
    say(f"measured {len(work.mine)} package(s) in {time.monotonic() - began:.1f} s")
    runs.profile = seen.profile
    at_once = workers()
    for place, (owner, file) in enumerate(work.files, 1):
        seconds = limit(seen.output, owner, work.least, at_once)
        name = relative(file, str(root))
        at = f"{name} ({place} of {len(work.files)})"
        say(f"{at}: started, each mutant limited to {seconds} s")
        began = time.monotonic()
        run = Path(tempfile.mkdtemp(dir=scratch))
        done = mutate(tools, run, file, seconds, at_once)
        spent = time.monotonic() - began
        outcome = gather(runs, tools.binary, run, name, done)
        say(f"{at}: ended in {spent:.1f} s: {outcome}")
    return runs


def mutated(root: Path, named: tuple[int, int], scratch: Path, *, gating: bool) -> int:
    """Measure, mutate and judge this shard of an adopting tree.

    Returns:
        0 when nothing is unexplained, 1 otherwise.

    """
    tools = toolchain()
    k, n = named
    every = listing(root, tools)
    work = (share_touched if gating else share)(root, every, named)
    if work.mine:
        where = f", shard {k}/{n}" if n > 1 else ""
        say(f"measuring coverage of {len(work.mine)} package(s){where}")
    runs = mutate_shard(tools, root, scratch, work)
    top = str(root)
    packages = {p.path: relative(p.directory, top) for p in every}
    shard_ = Shard(
        root=top,
        population=work.population,
        mine={relative(file, top) for _, file in work.files},
        blocks=read_coverage(runs.profile, packages),
        records=read_records(root),
    )
    return judge(shard_, runs, named)


def adoption(root: Path | None = None) -> str | Skip:
    """Find the tracked file that adopts the leg: its first step (#2895).

    Returns:
        The file, or the skip where the tree does not track it.

    """
    return ADOPTION if has(ADOPTION, root=root) else Skip(f"no {ADOPTION} tracked")


def runners(base: str, count: int) -> int:
    """Say how many of the leg's runners a change needs (#3059).

    Returns:
        `count`, or 0 where the leg would skip or no Go file changed.

    """
    if isinstance(adoption(), Skip):
        return 0
    touching = any(path.endswith(".go") for path in mutation_diff.changed(base))
    return count if touching else 0


def run(root: Path, named: tuple[int, int], *, gating: bool) -> int:
    """Run the leg on this shard, whole or in the gate.

    Returns:
        0 when nothing is unexplained or the leg skips, 1 otherwise.

    Raises:
        findings.RefusedError: Go or gomu cannot run, or the tree's own
            suite fails, under the language's name.

    """
    k, n = named
    adopted = adoption(root)
    if isinstance(adopted, Skip):
        summary(f"{k}/{n}\tskipped")
        return skipped(adopted.why, subject=findings.leg(label(LANGUAGE)))
    found = patterns(root)
    for hit in found:
        findings.finding(
            LANGUAGE,
            f"pattern in {hit}",
            [
                f"a {ADOPTION} pattern drops whole files from the run and the count;",
                f"record the mutant at its site instead: {FORM}",
            ],
        )
    if found:
        return EXIT_RED
    try:
        with tempfile.TemporaryDirectory() as scratch:
            return mutated(root, named, Path(scratch), gating=gating)
    except GoRefusedError as bad:
        raise findings.RefusedError(str(bad), bad.detail, subject=LANGUAGE) from bad


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None


def main(argv: list[str]) -> int:
    """Run the leg on the shard MUTANTS_SHARD names.

    Returns:
        The leg's status: 0 green or skipped, 1 red.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutants-go", description="Run this shard's Go mutants"
    )
    parser.add_subparsers(dest="mode").add_parser(
        "gate", help="judge the files the change touches"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    named = shard.parse(os.environ.get(SHARD, ""), SHARD)
    return run(Path.cwd().resolve(), named or (1, 1), gating=args.mode == "gate")
