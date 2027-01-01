r"""The Go mutation leg: would the suite fail? (#1356, #2191, #2977, #3237).

gomu changes the code one site at a time and runs the tests that reach it
against each change; a mutant the tests still pass is a SURVIVOR, and a
survivor is a named line to fix.

THE MEASURE IS "NO UNEXPLAINED SURVIVOR", NEVER A SCORE (#1336). Red
while any survivor stands. Its three outcomes, in order (#1981): delete
code it proves redundant, kill it with an assertion, or (the code must
stay, and no input can tell or no test can run the line) record it, at
its site, as equivalent or as unreachable, with a reason. gomu's own score
is never read.

ADOPTION IS THE TOOL'S OWN FILE. gomu has no config file; the one file
it reads is `.gomuignore`. A repository adopts by tracking one at its
root, and without it this skips clean, by name. It must hold NO
pattern: a pattern drops whole files from the run and from the count, a
denominator bought (#1336, "no number can be bought"). gomu finds the
nearest `.gomuignore` walking up from each file, so a pattern in ANY
tracked one is red, by name.

gomu's own comment, `//gomu:ignore`, is red by its file and line for the
same reason: it takes mutants out of the count, asks for no reason, and
cannot be seen to be stale.

THE RECORD OF A MUTANT IS A COMMENT AT ITS SITE, under one of two marks:

    //mutants:equivalent <type> <column> <original> <written> <reason>
    //mutants:unreachable <type> <column> <original> <written> <reason>

either trailing the mutant's line (code before the comment: its site is
that line) or alone on a line above it. Records stack: every record in
the unbroken run of record-only lines directly above a line has that
line as its site, so a line takes as many as it has mutants to explain.
The leg names every mutant as `path:line:column type original ->
mutated`, and the record is that name with the arrow left out (#3130):
<type> is the mutant's `type` in gomu's report, <column> its column,
<original> what it replaced and <written> what it wrote. Each text is
printed as one word that no other text shares, and the record repeats it
as it stands: a backslash is doubled, whitespace is its escape (`\s` for
a space, `\t`, `\n`, `\r`, any other `\uXXXX`), and an empty text is `\0`.

ONE RECORD EXPLAINS ONE SURVIVOR, the one it names, and leaves every other
on its line red (a guard's, below, explains more). Two mutants can share
one name: in `a && b && c` both operators' stand where `a` does, and gomu
tells them apart by their extent alone. Each that survives takes a record
of its own.

THE MARK IS THE CLAIM (#3134). `equivalent` says no input can tell the
mutant from the code, and explains one gomu reports SURVIVED.
`unreachable` says no test can run the code, and explains one it reports
NOT_COVERED: an error return after a call that cannot fail for the inputs
this code gives it, the reason saying which call and why. A guard that a
seam, a failing writer or a bad input can provoke takes a test. The mark is
no coverage exclusion: the coverage leg still counts the line as not run,
and a test that reaches it turns the record red.

A GUARD'S CLAIM IS WRITTEN ONCE, ON THE GUARD (#3155). An `unreachable`
record that names the guard explains that mutant and every NOT_COVERED one
that starts in its body. It names the one mutant of the guard that gomu
leaves open:

- the body emptied, an `empty_block`, which no test runs;
- where gomu reports that one NOT_VIABLE (the body holds an import's only
  use), the condition written `false`, a `branch_condition`, which
  survives, since the `if` itself runs.

For the second the body is the `empty_block` in the `if` whose brace follows
the condition, with every brace before it closed: a function literal in the
init opens a block too, and it is not the body. A guard's record is refused
where a test runs a mutant in the body, and in the second form where the
condition holds a call or a receive, a `(` or a `<-`, since `false` removes
that as well, and in the weekly run where gomu's report has no such block.
In the gate a change to the condition alone can leave the block out, and
every mutant in the body with it: the record then explains the one mutant it
names, and the weekly run judges the claim.

A record is red, by name, when it gives no type, when the fields after
the type are not a column, an original and a written text, when it gives
no reason, when it is in no mutated file, when the mutant it names takes
the other mark, when it names a guard and is refused, when only other
mutants survive at its site, each of which the message names, when another
record already explains its mutant, one in a guard's body included, or when
nothing survives there at all (stale: the mutant is now killed, or gone, or
the line below the records is blank or a comment, which holds no mutant). An
edit earlier in the line moves the column, and the record is red until its
reason is read again. IN THE GATE only a record whose site is a line the
change adds is held to that: gomu makes some of the mutants of the other
lines or none, and the weekly run holds every record. The belt delivers the
reader, never a record.

Each mutant is classed by its result's `status`:

- KILLED and TIMED_OUT are killed: the suite noticed, by failing or by
  not ending. The log names each that ended at a limit;
- SURVIVED and NOT_COVERED are red until a record explains them. gomu says
  which tests reach a mutant, so NOT_COVERED is its word;
- NOT_VIABLE is counted on its own and is never killed: the mutant does not
  compile, so no test was asked anything. It counts only when the error is
  the compiler's, naming a `.go` file and line;
- ERROR is counted with those where the tests do not compile under the
  mutant (an array made shorter than the index a test reads): the error
  begins `failed to build the tests:`, and the `output` has a line of the
  compiler's. No test and no record could answer it. gomu has built the
  unmutated tests before, so the compiler's words are about the mutant;
- any other ERROR, or any other status, was not judged, and is red. A build
  that was killed, or found the disk full, names no place. It is printed
  with the first line of gomu's error, or `no error given`, and after it the
  first line of the result's `output` that names a place as the compiler
  does, where one does.

ONE RUN PER SHARD. gomu builds each package once with its mutants
switchable, runs each mutant against the tests that reach it, stops at the
first failure, and holds each test program to a time and a heap it learns
from the unmutated tests. So the leg sets no limit of its own, and passes
`go test` no flag: `-exec` or `-json` after `--` would make gomu build one
program per mutant again. Workers are one per CPU on Linux; a Mac is a
developer's, and ran out of memory with four (93 GB, 2026-11-17), so there
it is one.

gomu EXITS 2 WHERE IT COULD NOT TELL (a package whose tests fail unmutated,
a file it cannot parse), and the leg is red with the end of its output. Its
output is copied to the log as it runs (#3165), so a shard that is cut off
shows how far it came.

WEEKLY, SOME VERDICTS ARE GIVEN TWICE (VERIFIED): `--verify` runs that many
mutants of each shard through gomu's other engine, one program each. A mutant
the two judge differently is red, with gomu's words. gomu warns wherever their
statuses differ, so a warning of two that are one verdict here (killed and
timed out) is said in the log and is no finding (#3262).

IT RUNS IN THE WORKING DIRECTORY, the module's root and the repository's top,
as the gate's own questions to git do. gomu writes its report and `.gomu/`
there. The leg reads the report and removes both; a `.gomu/` that was there before is
the clone's own, and stays. `--fresh`, always, so no stored result is
reused.

WHAT gomu STARTED ENDS WITH IT (#3143): it leads a session of its own
(belt/session.py), ended when it returns or when the leg is told to stop. A
test program that left gomu's process group is ended there.

GIT'S VARIABLES NAME NO REPOSITORY IN THE WEEKLY RUN ALONE (#3943).
belt/no_repository.py's are what a test is given, and gomu gives its tests
its own environment, in which it asks git itself for the lines of a change.
So the gate's run is given neither: its tests are the ones the test leg runs
under `belt measured` on the same commit.

THE REAL TOOLCHAIN, NEVER A SHIM, and a gomu built with an older Go than it
runs under is refused: belt/go_toolchain.py, shared with the coverage leg's
gobco (#2332).

GENERATED FILES ARE NOT MUTATED (gomu's own default; a survivor there
is fixed by the generator): Go's marker, before the package clause,
takes a file out of the population, so a record in one is in no
mutated file.

NO SHARD JUDGES (#3237). MUTANTS_SHARD=k/n (1 <= k <= n; belt/shard.py,
the one reader, #2199) is handed to gomu as `--shard`. gomu deals a
package's mutants out one by one, so a guard's mutants fall in several
shards, and a record's own in any of them. So a shard keeps its report in
MUTANTS_SUMMARY_DIR (creating it), and is red only where gomu fails or its
engines judge a mutant differently. `verdict` then has gomu join the
reports, which is where a shard that left none, or that ran other code, is
refused, and applies the records once. A run of one shard has nothing to
join, and its report is judged as it stands; with no MUTANTS_SUMMARY_DIR, as
in a clone, the run judges it itself.

TWO USES, ONE VERDICT. `audit:mutants` judges every mutant, weekly. The
gate (`gate`, `test:go-mutants`, #2977) judges the lines a change adds or
rewrites, by gomu's own `--changed-lines`, from belt/queue_head.py's base to
HEAD: a mutant is judged when the code it changes holds such a line. gomu
reads a renamed file as a new one, so all of it is judged. A clone with an
uncommitted edit is refused, since HEAD does not hold it. The gate's plan
asks `runners` first, and starts nothing for a change that touches no Go
(#3059).

THE GATE LISTS BEFORE A RUNNER STARTS (#3176). `listing`, a job of its
own, counts the change's mutants by gomu's dry run, which runs none, and
starts no more runners than gomu would give mutants to
(belt/mutation_diff.py's SLICE). Where there are none no runner starts, so
`listing` names the record nothing can match on a line the change adds, and
it holds every record's form in the whole tree, as the verdict does.

    belt mutants-go                       run this shard of every mutant
    belt mutants-go listing <n>           say which runners to start, n at most
    belt mutants-go gate                  run this shard of a change's mutants
    belt mutants-go verdict <dir>         judge the weekly shards' reports
    belt mutants-go verdict --gate <dir>  judge the gate's
"""

import argparse
import enum
import os
import re
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    arguments,
    decoded,
    findings,
    go_toolchain,
    limits,
    mutation_diff,
    shard,
    tracked,
    workflow_command,
)
from belt.go_toolchain import GoRefusedError, Toolchain, run_tool
from belt.mutation_diff import label
from belt.mutation_tools import GOMU
from belt.no_repository import NO_REPOSITORY
from belt.session import TICK, started
from belt.skipped import Skip, skipped
from belt.typed_std import group, required

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

# The leg's language: the subject of its findings, as its label names it.
LANGUAGE = "go"
SHARD = "MUTANTS_SHARD"
ADOPTION = GOMU.file
EXIT_RED = 1
# What gomu writes at the module root: its report, and its stored results.
REPORT = "mutation-report.json"
STORE = ".gomu"
# How many of a weekly shard's verdicts gomu runs again, one program each.
VERIFIED = "20"
# Where a shard keeps its report for the verdict, and judges nothing.
RESULTS = "MUTANTS_SUMMARY_DIR"


class Mark(enum.StrEnum):
    """What a record claims of the mutant it names, as it is written."""

    # No input can tell the mutant from the code.
    EQUIVALENT = "//mutants:equivalent"
    # No test can run the mutant's code.
    UNREACHABLE = "//mutants:unreachable"


class Judged(enum.StrEnum):
    """The verdict on a mutant the tests were asked about."""

    KILLED = "killed"
    SURVIVED = "survived"


# The mark that explains a mutant no test noticed, by gomu's status.
TAKES = {"SURVIVED": Mark.EQUIVALENT, "NOT_COVERED": Mark.UNREACHABLE}
# Why a record is refused on a mutant that takes the other mark.
REFUSED = {
    Mark.EQUIVALENT: (
        "records a mutant no test runs — untested is not equivalent; add a"
        f" test, or where none can run it, record it {Mark.UNREACHABLE}"
    ),
    Mark.UNREACHABLE: (
        "records a mutant a test runs — kill it with an assertion, or where no"
        f" input can tell, record it {Mark.EQUIVALENT}"
    ),
}
# The two mutants whose record claims a guard's whole body: the body emptied,
# and where that does not compile, the condition that is never true.
BODY = "empty_block"
NEVER_TAKEN = ("branch_condition", "false")
# Why the record of a guard is refused.
HOLDS_A_CALL = (
    "claims a branch whose condition holds a call or a receive, which `false`"
    " removes too — kill the mutant with an assertion, or where no input can"
    f" tell, record it {Mark.EQUIVALENT}"
)
UNPLACED = (
    "claims a branch whose body gomu names no mutant of — kill the mutant with"
    f" an assertion, or where no input can tell, record it {Mark.EQUIVALENT}"
)
TAKEN = (
    "claims a branch no test can take, and a test runs code in its body — kill"
    " the mutant with an assertion, or record on its own each one no test can run"
)
FORM = (
    "//mutants:<equivalent|unreachable> <type> <column> <original> <written> <reason>"
)
# A line that holds a record: the code before it, its mark and its
# fields. The three fields that name a mutant of its type are read
# together or not at all, and no line has a column of ten digits.
RECORD = re.compile(
    rf"(?P<before>.*?)(?P<mark>{'|'.join(Mark)})\s*(?P<kind>\S*)"
    r"(?:\s+(?P<column>[0-9]{1,9})\s+(?P<original>\S+)\s+(?P<written>\S+))?"
    r"\s*(?P<reason>.*?)\s*"
)
# gomu's own comment that leaves mutants out, as its parser reads one.
IGNORE = re.compile(r"//gomu:ignore(?=[: \t]|$)")
TIMED_OUT = "TIMED_OUT"
KILLED = frozenset({"KILLED", TIMED_OUT})
# What gomu says of a mutant its two engines give two statuses, and the two
# where they can be read.
DISAGREED = re.compile(
    r"Warning: (?P<words>schemata and overlay disagree on "
    r"(?:.*: schemata (?P<schemata>\w+), overlay (?P<overlay>\w+);)?.*)"
)
# What gomu says where nothing is selected, and it writes no report.
NOTHING = re.compile(
    r"^No (?:mutants selected from changed lines|files to mutate)", re.MULTILINE
)
# The line of gomu's dry run that says how many mutants it found.
FOUND = re.compile(r"^Total: (?P<count>[0-9]{1,9}) mutant\(s\) across ", re.MULTILINE)
# How gomu's error begins where the tests do not build under a mutant.
UNBUILT = "failed to build the tests:"
# A compiler error names its place: `file.go:LINE:COL: message`.
COMPILER = re.compile(r"\.go:\d+:\d+: ")
# Go's generated-code marker, which must precede the package clause.
GENERATED = re.compile(r"^// Code generated .* DO NOT EDIT\.$")
# Every package: its import path, its directory, its files, tab-separated.
LISTING = (
    '{{.ImportPath}}{{"\\t"}}{{.Dir}}{{range .GoFiles}}{{"\\t"}}{{.}}{{end}}'
    '{{range .CgoFiles}}{{"\\t"}}{{.}}{{end}}'
)
# How a mutant's text is spelled as one word; any other whitespace is its
# code point.
ESCAPES = {"\\": r"\\", " ": r"\s", "\t": r"\t", "\n": r"\n", "\r": r"\r"}
# The lines of a failed gomu run's output its refusal carries.
SHOWN = 40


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


@dataclass(frozen=True)
class Mutant:
    """One mutant as gomu's report names it."""

    # From the module root.
    path: str
    line: int
    column: int
    kind: str
    original: str
    mutated: str
    # The bytes of the code it changes, `end` left out.
    start: int
    end: int

    @property
    def name(self) -> Name:
        """The name a record gives it."""
        return Name(self.kind, self.column, word(self.original), word(self.mutated))

    @property
    def spelled(self) -> str:
        """Its place and its change, as every message names it."""
        kind, column, original, written = self.name
        return f"{self.path}:{self.line}:{column} {kind} {original} -> {written}"

    def within(self, body: Mutant) -> bool:
        """Whether it starts in the code another mutant changes.

        Returns:
            True for the other itself, too.

        """
        return self.path == body.path and body.start <= self.start < body.end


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

    @property
    def spelled(self) -> str:
        """Its location and mark, as every message about it begins."""
        return f"{self.path}:{self.line}: {self.mark}"


@dataclass
class Survivor:
    """One mutant no test noticed, and whether a record explains it."""

    mutant: Mutant
    # The mark a record that names it takes.
    takes: Mark
    explained: bool = False


@dataclass
class Verdict:
    """What one run of gomu found."""

    survivors: list[Survivor] = field(default_factory=list)
    killed: list[Mutant] = field(default_factory=list)
    # Those of the killed that ended at a limit, with no test failed.
    timed_out: list[Mutant] = field(default_factory=list)
    not_viable: list[Mutant] = field(default_factory=list)
    # Every mutant that empties a block, whatever became of it.
    blocks: list[Mutant] = field(default_factory=list)
    red: list[str] = field(default_factory=list)
    unjudged: list[str] = field(default_factory=list)

    def unexplained(self, mark: Mark) -> list[str]:
        """List the survivors no record explains, of those that take a mark.

        Returns:
            Each one's file, place and change, in the order reported.

        """
        return [
            s.mutant.spelled
            for s in self.survivors
            if s.takes is mark and not s.explained
        ]

    @property
    def survived(self) -> list[str]:
        """The unexplained survivors a test runs."""
        return self.unexplained(Mark.EQUIVALENT)

    @property
    def not_covered(self) -> list[str]:
        """The unexplained survivors no test runs."""
        return self.unexplained(Mark.UNREACHABLE)

    @property
    def green(self) -> bool:
        """Whether nothing is unexplained."""
        return not (self.survived or self.not_covered or self.red or self.unjudged)

    def at_site(self, record: Record) -> list[Survivor]:
        """Find what survives at a record's site.

        Returns:
            Each survivor there, in the order reported.

        """
        site = (record.path, record.site)
        return [s for s in self.survivors if (s.mutant.path, s.mutant.line) == site]

    def entered(self, body: Mutant) -> bool:
        """Whether a test runs any mutant in a block.

        Returns:
            True where one in it was killed, or survived a test that ran it.

        """
        ran = [s.mutant for s in self.survivors if s.takes is Mark.EQUIVALENT]
        return any(mutant.within(body) for mutant in [*self.killed, *ran])

    def unrun_in(self, body: Mutant) -> list[Survivor]:
        """List the mutants in a block that no test runs.

        Returns:
            Each one, in the order reported.

        """
        return [
            s
            for s in self.survivors
            if s.takes is Mark.UNREACHABLE and s.mutant.within(body)
        ]


def body_of(guard: Mutant, blocks: list[Mutant], source: bytes) -> Mutant | None:
    """Find the body of the `if` a condition's mutant names.

    It is the block that follows the condition. A block in the init, a
    function literal's, does not, and a block inside one opens in a brace that
    is not closed, as one inside the body does.

    Returns:
        The mutant that empties it; None where gomu made none.

    """
    condition = "".join(guard.original.split()).encode()
    follows = {}
    for block in blocks:
        before = b"".join(source[guard.start : block.start].split())
        if (
            block.within(guard)
            and before.count(b"{") == before.count(b"}")
            and before.endswith((b"if" + condition, b";" + condition))
        ):
            follows[block.start] = block
    return follows[min(follows)] if follows else None


@dataclass(frozen=True)
class Package:
    """One package `go list` names: its import path, directory and files."""

    path: str
    directory: str
    files: tuple[str, ...]


@dataclass(frozen=True)
class Result:
    """One mutant's result: its status, gomu's error and go's output, if any."""

    mutant: Mutant
    status: str
    error: str
    output: str

    @property
    def not_viable(self) -> bool:
        """Whether the compiler refused the mutant, or the tests under it.

        By the status and the compiler's own words: gomu built the unmutated
        tests before, so a place the compiler names is the mutant's doing.
        """
        if self.status == "NOT_VIABLE":
            said = self.error
        elif self.status == "ERROR" and self.error.startswith(UNBUILT):
            said = self.output
        else:
            return False
        return COMPILER.search(said) is not None

    @property
    def reason(self) -> str:
        """Why it was not judged: gomu's error, then the compiler's, a line each."""
        said = decoded.lines(self.error or "no error given")[0]
        lines = decoded.lines(self.output)
        compiler = next((line for line in lines if COMPILER.search(line)), None)
        return f"{said}: {compiler}" if compiler else said


def optional_text(result: dict[str, object], name: str, where: str) -> str:
    """Read a text gomu leaves out of a result where it is empty.

    Returns:
        The text; "" where it is missing or empty.

    """
    return decoded.as_str(result.get(name) or "", f"{where}.{name}")


def read_result(item: object, where: str, root: str) -> Result:
    """Decode one entry of a report's `results`.

    gomu names a file from the module root in a part's report, and by its
    absolute path in a whole run's.

    Returns:
        The result.

    """
    result = decoded.as_object(item, where)
    mutant = decoded.as_object(result.get("mutant"), f"{where}.mutant")

    def text(name: str) -> str:
        return decoded.as_str(mutant.get(name), f"{where}.mutant.{name}")

    def number(name: str) -> int:
        return decoded.as_int(mutant.get(name), f"{where}.mutant.{name}")

    return Result(
        mutant=Mutant(
            path=relative(text("filePath"), root),
            line=number("line"),
            column=number("column"),
            kind=text("type"),
            original=text("original"),
            mutated=text("mutated"),
            start=number("startOffset"),
            end=number("endOffset"),
        ),
        status=decoded.as_str(result.get("status"), f"{where}.status"),
        error=optional_text(result, "error", where),
        output=optional_text(result, "output", where),
    )


def read_report(source: bytes, root: str) -> list[Result]:
    """Decode gomu's JSON report.

    gomu writes `null` for no `results`; any field of another shape is
    refused by name, through `decoded`'s readers.

    Returns:
        Each result.

    Raises:
        decoded.UndecodableError: it is not a report, or it counts other
            mutants than it reports.

    """
    data = decoded.as_object(decoded.load_json(source), "the report")
    said = data.get("results")
    listed = [] if said is None else decoded.as_array(said, "results")
    counted = decoded.as_int(data.get("totalMutants"), "totalMutants")
    if counted != len(listed):
        raise decoded.UndecodableError(
            f"gomu counted {counted} mutants and reported {len(listed)}"
        )
    return [
        read_result(item, f"results[{index}]", root)
        for index, item in enumerate(listed)
    ]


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
    lines = decoded.lines(text)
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


def read_records() -> list[Record]:
    """Parse every record in a tracked Go file outside `vendor/`.

    Returns:
        One record per comment, malformed ones included.

    """
    return [
        record
        for path in tracked.files("*.go", ":!vendor/**")
        for record in records_in(path, decoded.text_file(Path(path)))
    ]


def patterns() -> list[str]:
    """Read every pattern in a tracked `.gomuignore`, at any depth.

    Returns:
        `file:line: pattern` for each line that is neither blank nor a
        comment.

    """
    found = []
    for path in tracked.files(ADOPTION, f"*/{ADOPTION}"):
        text = decoded.text_file(Path(path))
        for number, line in enumerate(decoded.lines(text), 1):
            bare = line.strip()
            if bare and not bare.startswith("#"):
                found.append(f"{path}:{number}: {line}")
    return found


def ignores() -> list[str]:
    """Find every `//gomu:ignore` in a tracked Go file outside `vendor/`.

    Returns:
        `file:line` for each.

    """
    return [
        f"{path}:{number}"
        for path in tracked.files("*.go", ":!vendor/**")
        for number, line in enumerate(decoded.lines(decoded.text_file(Path(path))), 1)
        if IGNORE.search(line)
    ]


def toolchain() -> Toolchain:
    """Find gomu and the real go, and refuse a gomu go cannot feed.

    Returns:
        The real go, the gomu binary, and the environment with the
        toolchain first.

    """
    return go_toolchain.toolchain("gomu")


def listing(tools: Toolchain) -> list[Package]:
    """List every package, sorted so every shard cuts the same list.

    Returns:
        Each package with its directory and Go files.

    Raises:
        GoRefusedError: `go list` failed, or printed a line that is no
            package's.

    """
    done = run_tool([tools.go, "list", "-f", LISTING, "./..."], tools.env)
    if done.returncode != 0:
        raise GoRefusedError(f"go list exited {done.returncode}")
    packages = []
    for line in sorted(decoded.lines(done.stdout)):
        path, *rest = line.split("\t")
        if not rest:
            raise GoRefusedError(f"go list named no directory: {line}")
        packages.append(Package(path, rest[0], tuple(rest[1:])))
    return packages


def generated(path: Path) -> bool:
    """Whether Go's generated-code marker precedes the package clause.

    Returns:
        True for a generated file.

    """
    for line in decoded.lines(decoded.text_file(path)):
        if line.startswith("package "):
            return False
        if GENERATED.match(line):
            return True
    return False


def workers() -> int:
    """Say how many mutants gomu judges at once, and say why where it is one.

    Returns:
        The CPUs the leg may use on Linux; 1 anywhere else.

    """
    if not limits.enforced():
        say(f"one mutant at a time on {sys.platform}: a developer's machine")
        return 1
    return os.process_cpu_count() or 1


def say(line: str) -> None:
    """Print one line of the leg's log, there from the moment it is said."""
    workflow_command.say(f"{label(LANGUAGE)}: {line}")


def command(base: str | None, *how: str) -> list[str]:
    """Spell one run of gomu, after its binary.

    Every mutant where `base` is None, else those on the lines the change
    adds since it. `how` is what the run does with them.

    Returns:
        The arguments.

    """
    lines = ["--changed-lines", "--base-sha", base] if base else ["--incremental=false"]
    return [
        "run",
        *lines,
        "--fresh",
        *how,
        *("--output", "json", "--fail-on-gate=false"),
        *("--workers", str(workers())),
    ]


@contextmanager
def written() -> Generator[Path]:
    """Take away what gomu writes at the module root, when it has been read.

    Stored results that were there before are the clone's own, and stay.

    Yields:
        Where gomu's report is, if it writes one.

    """
    report, store = Path(REPORT), Path(STORE)
    held = store.exists()
    report.unlink(missing_ok=True)
    try:
        yield report
    finally:
        report.unlink(missing_ok=True)
        if not held:
            shutil.rmtree(store, ignore_errors=True)


def gomu(tools: Toolchain, arguments: Sequence[str]) -> str:
    """Run gomu at the module root, its output copied to the log as it runs.

    Returns:
        Its output.

    Raises:
        GoRefusedError: it exited non-zero, with the end of its output.

    """
    with tempfile.NamedTemporaryFile() as scratch:
        output = Path(scratch.name)
        argv = [tools.binary, *arguments]
        with (
            started(argv, tools.env, None, None, output) as tool,
            output.open("rb") as said,
        ):
            running, begun = True, b""
            while running:
                time.sleep(TICK)
                running = tool.running()
                # The last line can be half written: its rest is the next read's.
                for part in said:
                    begun += part
                    if begun.endswith(b"\n"):
                        workflow_command.say(
                            decoded.shown_text(begun).removesuffix("\n")
                        )
                        begun = b""
            if begun:
                workflow_command.say(decoded.shown_text(begun))
        text = decoded.shown_text(output.read_bytes())
    status: int = tool.process.returncode
    if status != 0:
        raise GoRefusedError(
            f"gomu exited {status}; the end of its output:",
            decoded.lines(text)[-SHOWN:],
        )
    return text


class RecordError(Exception):
    """A sound record explains nothing, and the words that say why."""


def named_by(record: Record, name: Name, verdict: Verdict) -> Survivor:
    """Find the survivor a sound record names.

    One record explains one survivor: gomu can make two mutants of one name
    at one place (`a && b && c`), and each takes its own.

    Returns:
        One no other record explains, and of those one that takes the mark
        where any does.

    Raises:
        RecordError: there is none at its site.

    """
    here = verdict.at_site(record)
    named = [s for s in here if s.mutant.name == name]
    left = [s for s in named if not s.explained]
    if left:
        return next((s for s in left if s.takes is record.mark), left[0])
    if named:
        raise RecordError(
            f"is stale: another record explains {name.spelled} at line"
            f" {record.site} — delete it"
        )
    if here:
        others = ", ".join(s.mutant.name.spelled for s in here)
        raise RecordError(f"names {name.spelled}, but what survives here is {others}")
    raise RecordError(f"is stale: nothing survives at line {record.site} — delete it")


def never_entered(
    condition: Mutant, verdict: Verdict, *, weekly: bool
) -> Mutant | None:
    """Find the body behind a condition a record claims is never true.

    Returns:
        The mutant that empties it; None in the gate where the report has
        none, since the change is on the condition's lines alone, and so
        no mutant in the body is in the report either.

    Raises:
        RecordError: the condition acts, a weekly report has no such body, or
            the body emptied is a mutant of its own, for the record to name.

    """
    if "(" in condition.original or "<-" in condition.original:
        raise RecordError(HOLDS_A_CALL)
    source = Path(condition.path).read_bytes()
    body = body_of(condition, verdict.blocks, source)
    if body is None and weekly:
        raise RecordError(UNPLACED)
    if body is not None and body not in verdict.not_viable:
        raise RecordError(REFUSED[Mark.UNREACHABLE])
    return body


def explained_by(
    record: Record, name: Name, verdict: Verdict, *, weekly: bool
) -> list[Survivor]:
    """Find what a sound record explains.

    Returns:
        The survivor it names, and for a guard's every mutant in the body
        that no test runs.

    Raises:
        RecordError: it explains nothing.

    """
    survivor = named_by(record, name, verdict)
    body: Mutant | None = survivor.mutant
    if survivor.takes is not record.mark:
        claim = (record.mark, survivor.mutant.kind, survivor.mutant.mutated)
        if claim != (Mark.UNREACHABLE, *NEVER_TAKEN):
            raise RecordError(REFUSED[record.mark])
        body = never_entered(survivor.mutant, verdict, weekly=weekly)
    elif record.mark is Mark.EQUIVALENT or survivor.mutant.kind != BODY:
        body = None
    if body is None:
        return [survivor]
    if verdict.entered(body):
        raise RecordError(TAKEN)
    return [survivor, *verdict.unrun_in(body)]


def explain(
    records: list[tuple[Record, Name]],
    verdict: Verdict,
    added: dict[str, list[range]] | None,
) -> None:
    """Let each sound record explain its survivors, or say why it does not.

    `added` is the lines the change adds, by file, and None where every
    line was judged. gomu makes only some of the mutants of a line the
    change leaves, so a record there that explains nothing is the weekly
    run's to name.
    """
    for r, name in records:
        try:
            found = explained_by(r, name, verdict, weekly=added is None)
        except RecordError as why:
            if added is None or any(r.site in run for run in added.get(r.path, [])):
                verdict.red.append(f"{r.spelled} {r.kind} {why}")
            continue
        for survivor in found:
            survivor.explained = True


def judged(status: str) -> str:
    """Name the verdict gomu's status gives a mutant.

    Returns:
        Killed or survived; the status itself where it is neither.

    """
    if status in KILLED:
        return Judged.KILLED
    if status in TAKES:
        return Judged.SURVIVED
    return status


def classify(results: list[Result]) -> Verdict:
    """Class every result by gomu's status.

    Returns:
        The verdict, with no survivor explained yet.

    """
    verdict = Verdict()
    for result in results:
        mutant, status = result.mutant, result.status
        named = judged(status)
        if mutant.kind == BODY:
            verdict.blocks.append(mutant)
        if named == Judged.KILLED:
            verdict.killed.append(mutant)
            if status == TIMED_OUT:
                verdict.timed_out.append(mutant)
        elif named == Judged.SURVIVED:
            verdict.survivors.append(Survivor(mutant, TAKES[status]))
        elif result.not_viable:
            verdict.not_viable.append(mutant)
        else:
            verdict.unjudged.append(f"{status}: {mutant.spelled} — {result.reason}")
    return verdict


def sound(records: list[Record], population: set[str]) -> list[tuple[Record, Name]]:
    """Keep the records that can explain a mutant, each with its mutant's name.

    Returns:
        Those `malformed` says nothing of.

    """
    return [
        (r, r.name)
        for r in records
        if r.path in population and r.name is not None and r.reason
    ]


def malformed(records: list[Record], population: set[str]) -> list[str]:
    """Hold every record in the tree to its form.

    Returns:
        One message per record that cannot explain anything.

    """
    found = []
    for r in records:
        if r.path not in population:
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


def sources(tools: Toolchain) -> set[str]:
    """Name every file gomu could mutate, from the root.

    Returns:
        Each file of a package that no generator wrote.

    """
    root = str(Path.cwd())
    return {
        relative(f"{package.directory}/{file}", root)
        for package in listing(tools)
        for file in package.files
        if not generated(
            decoded.as_path(f"{package.directory}/{file}", "a file go list names")
        )
    }


@contextmanager
def reading() -> Generator[None]:
    """Refuse a report that is not gomu's.

    Raises:
        GoRefusedError: with what does not read.

    """
    try:
        yield
    except decoded.UndecodableError as err:
        raise GoRefusedError(f"gomu's report does not read: {err}") from err


def whole(report: Path) -> bool:
    """Whether a report is a whole run's, which gomu has nothing to merge with.

    Returns:
        False for a part's.

    """
    with reading():
        data = decoded.as_object(decoded.json_file(report), "the report")
    return "part" not in data


def results_in(report: Path) -> list[Result]:
    """Read a report.

    Returns:
        Each result.

    """
    with reading():
        return read_report(report.read_bytes(), str(Path.cwd()))


def left_by(report: Path, said: str) -> list[Result]:
    """Read the report a run of gomu left, by what it said.

    Returns:
        Each result; none where gomu said there was nothing to mutate.

    Raises:
        GoRefusedError: there is no report and no word why.

    """
    if report.is_file():
        return results_in(report)
    if NOTHING.search(said):
        return []
    raise GoRefusedError("gomu exited 0 and wrote no report")


def judge(tools: Toolchain, results: list[Result], base: str | None) -> int:
    """Class every result and record, and say what was found.

    Returns:
        0 when nothing is unexplained, 1 otherwise.

    """
    population = sources(tools)
    records = read_records()
    verdict = classify(results)
    if base is None and not results:
        verdict.unjudged.append("gomu made no mutant of the whole tree")
    verdict.red.extend(malformed(records, population))
    recorded = sound(records, population)
    explain(recorded, verdict, mutation_diff.added(base) if base else None)
    for mutant in verdict.timed_out:
        say(f"timed out: {mutant.spelled}")
    for site in verdict.survived:
        say(f"survived: {site}")
    for site in verdict.not_covered:
        say(f"not covered: {site}")
    for line in verdict.unjudged:
        findings.finding(LANGUAGE, f"not judged: {line}")
    for line in verdict.red:
        findings.finding(LANGUAGE, line)
    say(
        f"{len(results)} mutants, {len(verdict.killed)} killed,"
        f" {len(verdict.survived)} survived, {len(verdict.not_covered)} not covered,"
        f" {len(verdict.not_viable)} not viable, {len(recorded)} excluded"
    )
    if verdict.green:
        return 0
    findings.finding(
        LANGUAGE,
        "red — delete code a survivor proves redundant, kill each survivor"
        " with an assertion, add a test for each line no test runs, or"
        " record at its site a mutant no input can tell (equivalent) or no"
        f" test can reach (unreachable): {FORM}",
    )
    return EXIT_RED


def since() -> str:
    """Find what the gate judges the change from.

    gomu reads the lines of a change from HEAD, so a clone holds none that
    HEAD does not.

    Returns:
        The change's base.

    Raises:
        ExceptionGroup: a refusal for each tracked file with an uncommitted
            change.

    """
    if refused := mutation_diff.uncommitted(LANGUAGE):
        raise ExceptionGroup("the tree is not clean", refused)
    return mutation_diff.measured(LANGUAGE)


def judged_differently(said: str) -> list[str]:
    """Find the mutants gomu's two engines give different verdicts.

    Two statuses that are one verdict are said in the log. A warning whose
    statuses cannot be read is of two verdicts.

    Returns:
        gomu's words on each.

    """
    differing = []
    for found in DISAGREED.finditer(said):
        words = f"gomu's {required(found, 'words')}"
        schemata, overlay = group(found, "schemata"), group(found, "overlay")
        if schemata and overlay and judged(schemata) == judged(overlay):
            say(f"{words} — the same verdict by both engines")
        else:
            differing.append(words)
    return differing


def mutate(named: tuple[int, int], *, gating: bool) -> int:
    """Run gomu on this shard, and keep its report or judge it.

    A shard keeps it where RESULTS says and judges nothing: gomu deals a
    package's mutants out one by one, so a record's can be in any shard.

    Returns:
        0; 1 where gomu's engines judge a mutant differently or the run's own
        verdict is red.

    Raises:
        GoRefusedError: gomu failed, or this is a shard of several and
            RESULTS is unset.

    """
    k, n = named
    kept = os.environ.get(RESULTS)
    if n > 1 and not kept:
        raise GoRefusedError(
            f"shard {k}/{n} judges nothing, and {RESULTS} does not say where to"
            " keep its report"
        )
    base = since() if gating else None
    tools = toolchain()
    sampled = [] if gating else ["--verify", VERIFIED]
    running = tools if gating else replace(tools, env=tools.env | NO_REPOSITORY)
    with written() as report:
        said = gomu(running, command(base, "--shard", f"{k}/{n}", *sampled))
        results = left_by(report, said)
        if kept and report.is_file():
            Path(kept).mkdir(parents=True, exist_ok=True)
            shutil.copy(report, kept)
    differing = judged_differently(said)
    for words in differing:
        findings.finding(LANGUAGE, words)
    status = 0 if kept else judge(tools, results, base)
    return EXIT_RED if differing else status


def conclude(directory: Path, *, gating: bool) -> int:
    """Give the one verdict over every shard's report.

    gomu joins the parts of a run, and refuses parts that are not all of one.

    Returns:
        0 when nothing is unexplained, 1 otherwise.

    """
    base = since() if gating else None
    tools = toolchain()
    reports = list(directory.rglob(REPORT))
    if len(reports) == 1 and whole(reports[0]):
        return judge(tools, results_in(reports[0]), base)
    with written() as report:
        joining = ["merge", "--output", "json", "--fail-on-gate=false", str(directory)]
        results = left_by(report, gomu(tools, joining))
    return judge(tools, results, base)


def list_mutants(runners: int) -> int:
    """Count the mutants on the change's lines, and say which shards to start.

    They go to the step's output: no more than the leg's `runners`, and no
    more than gomu would give mutants to. Where there are none no shard
    starts, so a record on such a line is named here.

    Returns:
        0 when they are written; 1 where a record is malformed, or stale
        with no mutant to match.

    Raises:
        GoRefusedError: gomu's dry run gives no count.

    """
    base = since()
    tools = toolchain()
    said = gomu(tools, command(base, "--dry-run"))
    found = FOUND.search(said)
    if found is None and not NOTHING.search(said):
        raise GoRefusedError("gomu's dry run says no total")
    count = int(required(found, "count")) if found else 0
    population = sources(tools)
    records = read_records()
    verdict = Verdict(red=malformed(records, population))
    if not count:
        explain(sound(records, population), verdict, mutation_diff.added(base))
    for line in verdict.red:
        findings.finding(LANGUAGE, line)
    if verdict.red:
        return EXIT_RED
    say(f"{count} mutant(s) on the lines the change adds")
    mutation_diff.start(count, count, runners)
    return 0


def runners(base: str, count: int) -> int:
    """Say how many of the leg's runners a change needs (#3059).

    Returns:
        `count`, or 0 where the leg would skip or no Go file changed.

    """
    if isinstance(GOMU.adoption(), Skip):
        return 0
    touching = any(path.endswith(".go") for path in mutation_diff.changed(base))
    return count if touching else 0


def run(work: Callable[[], int]) -> int:
    """Do the leg's work where the tree adopts it.

    Returns:
        0 when nothing is unexplained or the leg skips, 1 otherwise.

    Raises:
        findings.RefusedError: Go or gomu cannot run, or the tree's own
            suite fails, under the language's name.

    """
    adopted = GOMU.adoption()
    if isinstance(adopted, Skip):
        return skipped(adopted.why, subject=findings.leg(label(LANGUAGE)))
    left_out = [
        *(f"pattern in {hit}" for hit in patterns()),
        *(f"//gomu:ignore at {hit}" for hit in ignores()),
    ]
    for hit in left_out:
        findings.finding(
            LANGUAGE,
            hit,
            [
                "it takes mutants out of the run and the count, with no reason",
                f"asked; record the mutant at its site instead: {FORM}",
            ],
        )
    if left_out:
        return EXIT_RED
    try:
        return work()
    except GoRefusedError as bad:
        raise findings.RefusedError(str(bad), bad.detail, subject=LANGUAGE) from bad


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None
    runners: int
    directory: Path
    gate: bool


def main(argv: list[str]) -> int:
    """Run the leg on the shard MUTANTS_SHARD names, or judge every shard's.

    Returns:
        The leg's status: 0 green or skipped, 1 red.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutants-go", description="Run this shard's Go mutants"
    )
    modes = parser.add_subparsers(dest="mode")
    lists = modes.add_parser(
        "listing", help="say which of the gate's runners to start, for GITHUB_OUTPUT"
    )
    lists.add_argument(
        "runners", type=arguments.count, help="the most runners to start"
    )
    modes.add_parser("gate", help="run this shard of the mutants a change touches")
    verdict = modes.add_parser("verdict", help="judge every shard's report")
    verdict.add_argument("directory", type=Path, help="where the shards' reports are")
    verdict.add_argument("--gate", action="store_true", help="the gate's shards")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.mode == "listing":
        return run(partial(list_mutants, runners=args.runners))
    if args.mode == "verdict":
        judging = partial(conclude, directory=args.directory, gating=args.gate)
        return run(judging)
    named = shard.parse(os.environ.get(SHARD, ""), SHARD) or (1, 1)
    return run(partial(mutate, named=named, gating=args.mode == "gate"))
