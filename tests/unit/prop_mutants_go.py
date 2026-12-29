"""mutants_go.py's readers and survivor classes, on inputs nobody wrote.

The properties of `test_mutants_go.py`'s fixed rows (#1555), over
generated Go files and gomu results:

- Round trip (T): a comment that records a mutant, of either mark, in a
  file's text reads back as its path, line, mark, mutator, column,
  original, written text and reason, and names its own line as the site
  when code precedes it, the first line below that is not a record alone
  when it stands alone; a line without one reads as nothing. Every
  character a comment can hold is one of its line (#3566).
- Round trip (T): the word that spells a mutant's text holds no
  whitespace and decodes back to the text, for any text, so no two
  texts share one.
- Invariance (V): a path relative to the root and back is the path.
- Invariance (V): a mutant no test noticed is explained by a sound record
  that names it at its site, under `unreachable` where gomu reports it
  NOT_COVERED and under `equivalent` where it reports it SURVIVED; without
  one it is red as what gomu reported, however near another record comes
  (its line, mark, mutator, column, original or written text alone may
  differ), whatever order the records come in and whatever lines the change
  adds.
- Invariance (V): every mutant of a planted tree has the one verdict its
  status, gomu's words on it and the records at its site give it (#3660):
  killed, by a limit or not; survived or not covered, until its record, or
  its guard's, explains it; not viable where the compiler says so; and not
  judged. Each record that explains nothing is red by its own words: every
  one weekly, and in the gate one on a line the change adds. The draws hold
  a guard's record on its emptied body and on its condition, over bodies a
  test runs, over conditions that act and over bodies gomu did not empty.
- Invariance (V): the leg says exactly that, and is red exactly where there
  is something to say, through each of its uses: one shard, a shard that
  keeps its report, the verdict over one report or over several, and the
  gate's of each; `listing` counts, and starts no more than it is given.
- Round trip (T): a report reads back as the results it was written of, a
  file named from the root or not; one with a field of another shape, and
  any other bytes, is refused.
- Invariance (V): each pattern in a `.gomuignore`, and each `//gomu:ignore`,
  is named by its line, and nothing else is.
- Refusal (R): a gomu or a go that fails, and output that is not theirs,
  is refused by name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import io
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, go_toolchain, mutation_diff
from belt import mutants_go as mg
from belt.typed_std import group, required

if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.support import shared as support

# A Go module's file paths: no `:` (module zips refuse one), no spaces.
SEGMENT = st.from_regex(r"[a-z][a-z0-9_.-]{0,6}", fullmatch=True)
PATH = st.lists(SEGMENT, min_size=1, max_size=3).map(lambda p: "/".join(p) + ".go")
# gomu's own names among them, the two a guard's record is about first.
KIND = st.one_of(
    st.sampled_from([mg.BODY, mg.NEVER_TAKEN[0], "conditional_binary"]),
    st.from_regex(r"[a-z][a-z_]{2,10}", fullmatch=True),
)
# What a comment can hold: any character but the newline that ends it,
# those another tool ends a line at drawn often (#3566).
COMMENT = st.text(
    st.one_of(
        st.sampled_from("ab \r\v\f\x1c\x1d\x1e\x85\u2028\u2029"),
        st.characters(codec="utf-8", exclude_characters="\n"),
    ),
    max_size=12,
)
REASON = COMMENT.map(lambda said: f"a{said}".rstrip())
CODE = st.sampled_from(["", "\t", "\tx := a + b ", "\treturn n "])
COLUMN = st.integers(1, 200)
# A mutant's text, as a record spells it.
TEXT = st.one_of(
    st.sampled_from(["<=", "!=", "-", "", '"a b"', '"ab"', r"\0"]), st.text(max_size=4)
).map(mg.word)
NAME = st.builds(mg.Name, KIND, COLUMN, TEXT, TEXT)
MARK = st.sampled_from(mg.Mark)
# What a record says: its site's line, its mark, and its mutant's name there.
PLACED = st.tuples(st.integers(1, 200), MARK, NAME)
Placed = tuple[int, mg.Mark, mg.Name]
# A record after its code, or the comment of a line that holds none.
Line = tuple[str, mg.Mark, mg.Name, str] | str


WORDED = re.compile(r"\\(?:u(?P<code>[0-9a-f]{4})|(?P<sign>.))")
SIGNS = {"s": " ", "t": "\t", "n": "\n", "r": "\r", "\\": "\\", "0": ""}


def text_of(word: str) -> str:
    """Decode the word that spells a mutant's text: `mg.word`'s inverse.

    Returns:
        The text.

    """

    def meant(escape: re.Match[str]) -> str:
        code = group(escape, "code")
        return chr(int(code, 16)) if code else SIGNS[required(escape, "sign")]

    return WORDED.sub(meant, word)


# Any text, whitespace of every kind and backslashes among it.
@given(st.one_of(st.text(), st.text(alphabet=" \t\n\r\f\v\x85\u2028\\0stu")))
def test_a_word_decodes_to_its_text(text: str) -> None:
    """One word, and the text again from it."""
    word = mg.word(text)
    assert word.split() == [word]
    assert text_of(word) == text


# A record in a file reads back as the comment written.
@given(
    PATH,
    st.lists(
        st.one_of(COMMENT, st.tuples(CODE, MARK, NAME, REASON)),
        max_size=8,
    ),
)
def test_records_read_back(path: str, lines: list[Line]) -> None:
    """Every field and its site; a plain line is no record."""
    text = "".join(
        f"\tx++ // {line}\n"
        if isinstance(line, str)
        else f"{line[0]}{line[1]} {line[2].spelled} {line[3]}\n"
        for line in lines
    )
    held = [
        n for n, line in enumerate(lines, 1) if isinstance(line, str) or line[0].strip()
    ]
    ends = [*held, len(lines) + 1]
    assert mg.records_in(path, text) == [
        mg.Record(
            path,
            n,
            min(e for e in ends if e >= n),
            line[1],
            line[2].kind,
            line[2],
            line[3],
        )
        for n, line in enumerate(lines, 1)
        if not isinstance(line, str)
    ]


# A path from the root, as the leg spells the root: a resolved Path's.
@given(PATH, st.lists(SEGMENT, min_size=1, max_size=3))
def test_relative_strips_the_root(path: str, root: list[str]) -> None:
    """root/path is path; the root itself is empty."""
    top = "/" + "/".join(root)
    assert mg.relative(f"{top}/{path}", top) == path
    assert not mg.relative(top, top)


def draw_near(draw: st.DrawFn) -> tuple[Placed, list[Placed]]:
    """Draw the record that explains a mutant, and others that do not.

    Returns:
        The record, and the others, some of which differ in one field.

    """
    placed = draw(PLACED)
    line, mark, name = placed
    near = st.one_of(
        PLACED,
        st.integers(1, 200).map(lambda other: (other, mark, name)),
        MARK.map(lambda other: (line, other, name)),
        KIND.map(lambda other: (line, mark, name._replace(kind=other))),
        COLUMN.map(lambda other: (line, mark, name._replace(column=other))),
        TEXT.map(lambda other: (line, mark, name._replace(original=other))),
        TEXT.map(lambda other: (line, mark, name._replace(written=other))),
    )
    return placed, draw(
        st.lists(near.filter(lambda other: other != placed), max_size=4)
    )


near_records = st.composite(draw_near)


# Explained, or a survivor or not covered as gomu reports it.
@given(
    st.data(),
    PATH,
    near_records(),
    st.sampled_from(["explained", "red"]),
    st.one_of(st.none(), st.lists(st.builds(range, COLUMN, COLUMN), max_size=3)),
)
def test_three_classes(
    data: st.DataObject,
    path: str,
    drawn: tuple[Placed, list[Placed]],
    how: str,
    added: list[range] | None,
) -> None:
    """The class follows gomu's status and a sound record under its mark."""
    placed, others = drawn
    records = data.draw(
        st.permutations([
            mg.Record(path, line, line, mark, name.kind, name, "why")
            for line, mark, name in (
                [*others, placed] if how == "explained" else others
            )
        ])
    )
    line, mark, name = placed
    unrun = mark is mg.Mark.UNREACHABLE
    mutant = mg.Mutant(
        path,
        line,
        name.column,
        name.kind,
        text_of(name.original),
        text_of(name.written),
        1,
        2,
    )
    status = "NOT_COVERED" if unrun else "SURVIVED"
    verdict = mg.classify([mg.Result(mutant, status, "", "")])
    mg.explain(mg.sound(records, {path}), verdict, None if added is None else {path: added})
    red = [mutant.spelled] if how == "red" else []
    assert (verdict.survived, verdict.not_covered) == (
        ([], red) if unrun else (red, [])
    )


# --- a planted tree, and what every mutant and record of it comes to ---

COMPILER = "a/a.go:3:9: undefined: x"
# What gomu says of a mutant that no test was asked about: the status, its
# error, go's output, and the reason the leg gives where it is not judged.
UNASKED = [
    ("NOT_VIABLE", COMPILER, "", None),
    ("ERROR", f"{mg.UNBUILT} exit 1", f"# a\n{COMPILER}\nFAIL", None),
    ("NOT_VIABLE", "signal: killed\nand more", "", "signal: killed"),
    ("ERROR", COMPILER, "", COMPILER),
    ("ERROR", f"{mg.UNBUILT} exit 1", "no space left", f"{mg.UNBUILT} exit 1"),
    ("ERROR", "gone", f"x\n{COMPILER}", f"gone: {COMPILER}"),
    ("ERROR", "", "", "no error given"),
    ("PENDING", "", COMPILER, f"no error given: {COMPILER}"),
]


@dataclass
class Expected:
    """What the leg owes a planted tree: each list a line per mutant or record."""

    killed: list[str] = field(default_factory=list)
    timed_out: list[str] = field(default_factory=list)
    survived: list[str] = field(default_factory=list)
    not_covered: list[str] = field(default_factory=list)
    not_viable: list[str] = field(default_factory=list)
    unjudged: list[str] = field(default_factory=list)
    # What is red wherever its record stands: a form that names no mutant.
    malformed: list[str] = field(default_factory=list)
    # What explains nothing, by its site: red where that line is judged.
    idle: list[tuple[str, int, str]] = field(default_factory=list)
    # How many records are sound.
    recorded: int = 0


@dataclass
class Planted:
    """A Go file as it is written, line by line, and what gomu says of it."""

    path: str
    weekly: bool
    lines: list[str] = field(default_factory=list)
    results: list[mg.Result] = field(default_factory=list)
    expected: Expected = field(default_factory=Expected)

    @property
    def text(self) -> str:
        """The file."""
        return "".join(f"{line}\n" for line in self.lines)

    def add(self, line: str) -> None:
        """Write one line."""
        self.lines.append(line)

    def mutant(self, kind: str, change: tuple[str, str], span: range) -> mg.Mutant:
        """Name a mutant on the line written next, by the bytes it changes.

        Returns:
            The mutant, its column where its bytes begin.

        """
        start = len(self.text.encode())
        return mg.Mutant(
            self.path,
            len(self.lines) + 1,
            span.start + 1,
            kind,
            *change,
            start + span.start,
            start + span.stop,
        )

    def judge(self, mutant: mg.Mutant, status: str, error: str = "") -> None:
        """Have gomu give a mutant a status."""
        self.results.append(mg.Result(mutant, status, error, ""))

    def record(self, mark: mg.Mark, name: mg.Name, why: str | None = None) -> None:
        """Write a sound record alone on a line, idle for `why` where given."""
        self.add(f"\t{mark} {name.spelled} a reason")
        self.expected.recorded += 1
        if why is not None:
            said = f"{self.path}:{len(self.lines)}: {mark} {name.kind} {why}"
            self.expected.idle.append((self.path, len(self.lines) + 1, said))


def draw_unasked(draw: st.DrawFn, planted: Planted, mutant: mg.Mutant) -> None:
    """Have gomu ask no test about a mutant, in one of its ways."""
    status, error, output, reason = draw(st.sampled_from(UNASKED))
    planted.results.append(mg.Result(mutant, status, error, output))
    if reason is None:
        planted.expected.not_viable.append(mutant.spelled)
    else:
        planted.expected.unjudged.append(f"{status}: {mutant.spelled} — {reason}")


ALONE = ["none", "right", "other mark", "misnamed", "no type", "no name", "no reason"]


def draw_statement(draw: st.DrawFn, planted: Planted) -> None:
    """Write a statement with one mutant, or two of one name, and its records."""
    kind = draw(KIND)
    # `false` is a guard's own, and no statement's.
    change = (text_of(draw(TEXT)), text_of(draw(TEXT)))
    status = draw(st.sampled_from([*mg.TAKES, *mg.TAKES, "KILLED", "TIMED_OUT", ""]))
    how = draw(st.sampled_from(ALONE))
    twin = status in mg.TAKES and how == "right" and draw(st.booleans())
    expected = planted.expected
    line = len(planted.lines) + (2 if how != "none" else 1)
    name = mg.Name(kind, 2, *map(mg.word, change))
    survives = status in mg.TAKES
    mark = mg.TAKES.get(status, draw(MARK))
    stale = f"is stale: nothing survives at line {line} — delete it"
    match how:
        case "none":
            pass
        case "right":
            planted.record(mark, name, None if survives else stale)
        case "other mark":
            other = next(m for m in mg.Mark if m is not mark)
            planted.record(other, name, mg.REFUSED[other] if survives else stale)
        case "misnamed":
            wrong = name._replace(column=3)
            here = f"names {wrong.spelled}, but what survives here is {name.spelled}"
            planted.record(mark, wrong, here if survives else stale)
        case _:
            form, why = {
                "no type": ("", " names no mutator"),
                "no name": (
                    f" {kind} because",
                    f" {kind} names no mutant: write its column, what it replaced"
                    " and what it wrote after its type",
                ),
                "no reason": (f" {name.spelled}", f" {kind} gives no reason"),
            }[how]
            planted.add(f"\t{mark}{form}")
            at = f"{planted.path}:{len(planted.lines)}: {mark}"
            expected.malformed.append(f"{at}{why}")
    mutant = planted.mutant(kind, change, range(1, 2))
    planted.add("\tx++")
    if not status:
        draw_unasked(draw, planted, mutant)
        return
    planted.judge(mutant, status)
    if twin:
        planted.judge(mutant, status)
    left = [mutant.spelled] * (1 if twin or how != "right" else 0)
    match status:
        case "SURVIVED":
            expected.survived += left
        case "NOT_COVERED":
            expected.not_covered += left
        case _:
            expected.killed.append(mutant.spelled)
            if status == mg.TIMED_OUT:
                expected.timed_out.append(mutant.spelled)


# A guard's init, the last with a block of its own, which is not the body.
INITS = ["", "err := f(); ", "err := Each(func() { n++ }); "]
CONDITIONS = ["err != nil", "x  <  0", "held(x)", "<-done"]
BODY = st.lists(
    st.tuples(
        st.sampled_from(["\t\tn++", "\t\tif y { n++ }"]),
        st.sampled_from(["NOT_COVERED", "NOT_COVERED", "NOT_COVERED", "KILLED"]),
    ),
    max_size=3,
)


def draw_guard(draw: st.DrawFn, planted: Planted) -> None:
    """Write an `if` no test takes, or one a test does, under a guard's record.

    The record names the body emptied, or the condition written `false`,
    whose emptied body gomu then found not viable, or left open, or did not
    make.
    """
    init, condition = draw(st.sampled_from(INITS)), draw(st.sampled_from(CONDITIONS))
    body = draw(BODY)
    form = draw(st.sampled_from([mg.BODY, mg.NEVER_TAKEN[0]]))
    recorded = draw(st.integers(0, 4)) > 0
    emptied = "NOT_COVERED"
    if form != mg.BODY:
        emptied = draw(st.sampled_from(["NOT_VIABLE", "NOT_VIABLE", "", emptied]))
    entered = any(status == "KILLED" for _, status in body)
    why = None
    if form != mg.BODY and ("(" in condition or "<-" in condition):
        why = mg.HOLDS_A_CALL
    elif not emptied:
        why = mg.UNPLACED if planted.weekly else None
    elif form != mg.BODY and emptied == "NOT_COVERED":
        why = mg.REFUSED[mg.Mark.UNREACHABLE]
    elif entered:
        why = mg.TAKEN
    head = f"\tif {init}{condition} {{"
    inside = "".join(f"{line}\n" for line, _ in body)
    opens = len(head) - 1
    closes = len(f"{head}\n{inside}\t}}")
    spans = {mg.BODY: range(opens, closes), mg.NEVER_TAKEN[0]: range(1, closes)}
    changes = {
        mg.BODY: ("{...}", "{}"),
        mg.NEVER_TAKEN[0]: (condition, mg.NEVER_TAKEN[1]),
    }
    if recorded:
        name = planted.mutant(form, changes[form], spans[form]).name
        planted.record(mg.Mark.UNREACHABLE, name, why)
    explained = recorded and why is None
    expected = planted.expected
    if emptied:
        block = planted.mutant(mg.BODY, changes[mg.BODY], spans[mg.BODY])
        planted.judge(block, emptied, COMPILER if emptied == "NOT_VIABLE" else "")
        if emptied == "NOT_VIABLE":
            expected.not_viable.append(block.spelled)
        elif not explained:
            expected.not_covered.append(block.spelled)
    if form != mg.BODY:
        guard = planted.mutant(form, changes[form], spans[form])
        planted.judge(guard, "SURVIVED")
        expected.survived += [] if explained else [guard.spelled]
    if "func" in init:
        at = head.index("{")
        literal = planted.mutant(mg.BODY, changes[mg.BODY], range(at, at + 7))
        planted.judge(literal, "KILLED")
        expected.killed.append(literal.spelled)
    planted.add(head)
    for line, status in body:
        at = line.find("{")
        kind, span = ("increment", range(2, 5)) if at < 0 else (mg.BODY, range(at, at + 7))
        mutant = planted.mutant(kind, changes.get(kind, ("++", "--")), span)
        planted.judge(mutant, status)
        planted.add(line)
        if status == "KILLED":
            expected.killed.append(mutant.spelled)
        elif not (explained and emptied):
            expected.not_covered.append(mutant.spelled)
    planted.add("\t}")


@dataclass
class Tree:
    """A module's files, gomu's report of them, and what the leg owes it."""

    files: dict[str, str]
    results: list[mg.Result]
    # Each file's lines the change adds; None for the weekly run.
    added: dict[str, list[range]] | None
    expected: Expected

    @property
    def red(self) -> list[str]:
        """Each record the leg names, in no order."""
        return self.expected.malformed + [
            said
            for path, site, said in self.expected.idle
            if self.added is None or range(site, site + 1) in self.added[path]
        ]


def draw_tree(draw: st.DrawFn) -> Tree:
    """Draw one or two files of statements and guards, weekly or in the gate.

    Returns:
        The tree, gomu's results in an order of their own.

    """
    weekly = draw(st.booleans())
    expected = Expected()
    files: dict[str, str] = {}
    results: list[mg.Result] = []
    added: dict[str, list[range]] = {}
    for path in draw(
        st.lists(st.sampled_from(["a.go", "b/b.go", "b/c.go"]), min_size=1, unique=True)
    ):
        planted = Planted(path, weekly, expected=expected)
        planted.add("package p")
        for guard in draw(st.lists(st.booleans(), max_size=4)):
            (draw_guard if guard else draw_statement)(draw, planted)
            planted.add(draw(st.sampled_from(["", "\t// a comment", "\ty()"])))
        files[path] = planted.text
        results += planted.results
        lines = range(1, len(planted.lines) + 1)
        added[path] = [range(n, n + 1) for n in lines if draw(st.booleans())]
    shuffled = draw(st.permutations(results))
    return Tree(files, shuffled, None if weekly else added, expected)


TREE = st.composite(draw_tree)()


def plant(root: Path, files: dict[str, str]) -> None:
    """Write files under a directory."""
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)


@given(TREE)
def test_every_mutant_has_the_one_verdict_its_site_gives_it(tree: Tree) -> None:
    """Each class holds what was planted for it, and each idle record is red."""
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        plant(Path(scratch), tree.files)
        patched.chdir(scratch)
        records = [r for p, text in tree.files.items() for r in mg.records_in(p, text)]
        verdict = mg.classify(tree.results)
        verdict.red.extend(mg.malformed(records, set(tree.files)))
        recorded = mg.sound(records, set(tree.files))
        mg.explain(recorded, verdict, tree.added)
    expected = tree.expected
    assert Counter(m.spelled for m in verdict.killed) == Counter(expected.killed)
    assert Counter(m.spelled for m in verdict.timed_out) == Counter(expected.timed_out)
    assert Counter(m.spelled for m in verdict.not_viable) == Counter(
        expected.not_viable
    )
    assert Counter(verdict.survived) == Counter(expected.survived)
    assert Counter(verdict.not_covered) == Counter(expected.not_covered)
    assert Counter(verdict.unjudged) == Counter(expected.unjudged)
    assert Counter(verdict.red) == Counter(tree.red)
    assert len(recorded) == expected.recorded


# --- gomu's report ---


def written_out(results: list[mg.Result], prefix: str = "") -> dict[str, object]:
    """Write results as gomu's report holds them.

    Returns:
        The report: a text of a result that is empty is left out.

    """
    listed = [
        {
            "mutant": {
                "filePath": f"{prefix}{result.mutant.path}",
                "line": result.mutant.line,
                "column": result.mutant.column,
                "type": result.mutant.kind,
                "original": result.mutant.original,
                "mutated": result.mutant.mutated,
                "startOffset": result.mutant.start,
                "endOffset": result.mutant.end,
            },
            "status": result.status,
            **({"error": result.error} if result.error else {}),
            **({"output": result.output} if result.output else {}),
        }
        for result in results
    ]
    return {"totalMutants": len(results), "results": listed}


NUMBER = st.integers(0, 10**6)
WORDS = st.text(max_size=6)
MUTANT = st.builds(
    mg.Mutant, PATH, NUMBER, NUMBER, WORDS, WORDS, WORDS, NUMBER, NUMBER
)
RESULTS = st.lists(st.builds(mg.Result, MUTANT, WORDS, WORDS, WORDS), max_size=4)


@given(RESULTS, st.sampled_from(["", "/r/t/"]), st.booleans())
def test_a_report_reads_back(
    results: list[mg.Result], prefix: str, null: bool
) -> None:
    """Every field of every result, its file from the root."""
    report = written_out(results, prefix)
    if null and not results:
        report["results"] = None
    assert mg.read_report(json.dumps(report).encode(), "/r/t") == results


# A value of another shape than any field's own takes.
ODD = st.sampled_from([None, True, 1.5, [], {}, [1], {"a": 1}])
FIELDS = ["filePath", "line", "column", "type", "original", "mutated"]


@given(st.data(), RESULTS.filter(bool), ODD)
def test_a_report_with_a_field_of_another_shape_is_refused(
    data: st.DataObject, results: list[mg.Result], odd: object
) -> None:
    """The field by its name; a count that is not the list's, by both."""
    report = json.loads(json.dumps(written_out(results)))
    one = data.draw(st.integers(0, len(results) - 1))
    item = report["results"][one]
    where = data.draw(st.sampled_from(["count", "result", "mutant", "status", *FIELDS]))
    match where:
        case "count":
            report["totalMutants"] += 1
            said = f"gomu counted {len(results) + 1} mutants and reported"
        case "result":
            report["results"][one] = [item]
            said = rf"^results\[{one}\] is not an object"
        case "mutant" | "status":
            item[where] = odd if where == "status" else [odd]
            said = rf"^results\[{one}\]\.{where} is not a"
        case _:
            item["mutant"][where] = odd
            said = rf"^results\[{one}\]\.mutant\.{where} is not a"
    with pytest.raises(decoded.UndecodableError, match=said):
        mg.read_report(json.dumps(report).encode(), "/r")


@given(st.one_of(st.binary(max_size=30), ODD.map(lambda v: json.dumps(v).encode())))
def test_any_other_bytes_are_no_report(source: bytes) -> None:
    """Refused, in the belt's one way."""
    with pytest.raises(decoded.UndecodableError):
        mg.read_report(source, "/r")


# --- the leg ---

TASK = "audit:mutants"
LABEL = f"{TASK}: go"


class Ran(NamedTuple):
    """One run of the leg: its status, and what it printed."""

    status: int
    out: list[str]
    err: list[str]


@dataclass
class Machine:
    """What go and gomu answer, and what gomu was asked."""

    listed: str
    list_status: int = 0
    said: str = ""
    status: int = 0
    report: dict[str, object] | None = None
    asked: list[list[str]] = field(default_factory=list)

    def go(self, argv: list[str], env: object) -> subprocess.CompletedProcess[str]:
        """Answer `go list`.

        Returns:
            The planted packages, under the planted status.

        """
        del env
        return subprocess.CompletedProcess(argv, self.list_status, self.listed)

    @contextlib.contextmanager
    def gomu(
        self, argv: list[str], env: object, cwd: object, cap: object, output: Path
    ) -> Generator[SimpleNamespace]:
        """Run as gomu does: say what is planted, and leave the report.

        Yields:
            The ended tool.

        """
        del env, cwd, cap
        self.asked.append(argv[1:])
        output.write_text(self.said)
        if self.report is not None:
            Path(mg.REPORT).write_text(json.dumps(self.report))
        yield SimpleNamespace(
            running=lambda: False, process=SimpleNamespace(returncode=self.status)
        )


def run(
    root: Path,
    machine: Machine,
    argv: list[str],
    added: dict[str, list[range]] | None = None,
    **environment: str,
) -> Ran:
    """Run the leg in a tree, with go, gomu and the change stood in for.

    Returns:
        The run; a refusal's finding is printed as the launcher prints it.

    """
    out, err = io.StringIO(), io.StringIO()
    tools = go_toolchain.Toolchain("go", "gomu", {})
    with (
        pytest.MonkeyPatch.context() as patched,
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
    ):
        for name, value in {
            "MISE_TASK_NAME": TASK,
            "ORG_FINDINGS": "",
            **environment,
        }.items():
            patched.setenv(name, value)
        patched.chdir(root)
        patched.setattr(go_toolchain, "toolchain", lambda name: tools)
        patched.setattr(mg, "run_tool", machine.go)
        patched.setattr(mg, "started", machine.gomu)
        patched.setattr(mg, "TICK", 0)
        patched.setattr(mutation_diff, "measured", lambda language: "base")
        patched.setattr(mutation_diff, "uncommitted", lambda language: [])
        patched.setattr(mutation_diff, "added", lambda base: added)
        try:
            status = mg.main(argv)
        except findings.RefusedError as refused:
            refused.write()
            status = refused.status
    return Ran(status, out.getvalue().splitlines(), err.getvalue().splitlines())


def packages(root: Path, files: dict[str, str]) -> str:
    """List the Go files' packages as go does, a directory to a line.

    Returns:
        What `go list` prints.

    """
    held: dict[Path, list[str]] = {}
    for path in files:
        held.setdefault((root / path).parent, []).append(Path(path).name)
    return "".join(
        "\t".join([f"example.com/{at.name}", str(at), *names]) + "\n"
        for at, names in held.items()
    )


def owed(tree: Tree) -> tuple[Counter[str], Counter[str]]:
    """Spell what the leg prints of a tree it judges, in no order.

    Returns:
        The log's lines and the findings'.

    """
    expected = tree.expected
    empty = tree.added is None and not tree.results
    unjudged = [
        *expected.unjudged,
        *(["gomu made no mutant of the whole tree"] if empty else []),
    ]
    log = [
        *(f"timed out: {one}" for one in expected.timed_out),
        *(f"survived: {one}" for one in expected.survived),
        *(f"not covered: {one}" for one in expected.not_covered),
        (
            f"{len(tree.results)} mutants, {len(expected.killed)} killed,"
            f" {len(expected.survived)} survived,"
            f" {len(expected.not_covered)} not covered,"
            f" {len(expected.not_viable)} not viable, {expected.recorded} excluded"
        ),
    ]
    red = [*(f"not judged: {one}" for one in unjudged), *tree.red]
    if red or expected.survived or expected.not_covered:
        red.append(
            "red — delete code a survivor proves redundant, kill each survivor"
            " with an assertion, add a test for each line no test runs, or record"
            " at its site a mutant no input can tell (equivalent) or no test can"
            f" reach (unreachable): {mg.FORM}"
        )
    return (
        Counter(f"{LABEL}: {line}" for line in log),
        Counter(f"{LABEL}: {line}" for line in red),
    )


class Warned(NamedTuple):
    """A warning of gomu's that its two engines differ, and what it comes to."""

    said: str
    red: bool


def draw_warning(draw: st.DrawFn) -> Warned:
    """Draw one warning, its statuses of one verdict, of two, or not there.

    Returns:
        The warning.

    """
    one, other = (
        draw(st.sampled_from(["KILLED", "TIMED_OUT", "SURVIVED", "NOT_COVERED", "ERROR"]))
        for _ in range(2)
    )
    words = "schemata and overlay disagree on a.go:3"
    if draw(st.integers(0, 4)) == 0:
        return Warned(words, red=True)
    classes = [{"KILLED", "TIMED_OUT"}, {"SURVIVED", "NOT_COVERED"}, {"ERROR"}]
    alike = any({one, other} <= group_ for group_ in classes)
    said = f"{words}: schemata {one}, overlay {other}; which is right is unknown"
    return Warned(said, red=not alike)


WARNINGS = st.lists(st.composite(draw_warning)(), max_size=2)
USES = ["run", "kept", "one report", "whole", "parts"]


# Every use of the leg that judges, over one tree.
@given(TREE, st.sampled_from(USES), WARNINGS)
@example(Tree({"a.go": "package p\n"}, [], None, Expected()), "run", [])
def test_the_leg_says_what_every_mutant_came_to(
    track: support.Track, tree: Tree, use: str, warnings: list[Warned]
) -> None:
    """The log, the findings and the status, weekly and in the gate."""
    gate = tree.added is not None
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve() / "tree"
        root.mkdir()
        plant(root, tree.files | {mg.ADOPTION: "# none\n"})
        track(root)
        machine = Machine(packages(root, tree.files))
        report = written_out(tree.results, "" if use == "parts" else f"{root}/")
        kept = root.parent / "kept"
        environment = {}
        if use in {"run", "kept"}:
            argv = ["gate"] if gate else []
            machine.report = report
            machine.said = "".join(f"Warning: {w.said}\n" for w in warnings)
        else:
            warnings = []
            argv = ["verdict", *(["--gate"] if gate else []), str(kept)]
            parts = {"one report": 1, "whole": 1, "parts": 2}[use]
            for k in range(parts):
                own = report if use == "whole" else {**report, "part": {"index": k}}
                plant(kept, {f"{k}/{mg.REPORT}": json.dumps(own)})
            machine.report = report
        if use == "kept":
            environment = {mg.RESULTS: str(kept), mg.SHARD: "2/3"}
        ran = run(root, machine, argv, tree.added, **environment)
        assert not (root / mg.REPORT).exists()
        if use == "kept":
            assert json.loads((kept / mg.REPORT).read_text()) == report
    log, red = Counter[str](), Counter[str]()
    if use != "kept":
        log, red = owed(tree)
    for warning in warnings:
        words = f"{LABEL}: gomu's {warning.said}"
        if warning.red:
            red[words] += 1
        else:
            log[f"{words} — the same verdict by both engines"] += 1
    copied = Counter(machine.said.splitlines())
    single = [x for x in ran.out if x.startswith(f"{LABEL}: one mutant at a time on ")]
    assert Counter(ran.out) - copied - Counter(single) == log
    assert Counter(ran.err) == red
    assert ran.status == int(bool(red))
    assert len(machine.asked) == (0 if use == "whole" else 1)


# How gomu, go or the shard's name can fail, and what is said of it.
@given(
    st.sampled_from(["gomu", "mute", "go", "line", "shard", "nowhere", "report"]),
    st.integers(1, 99),
    st.lists(st.from_regex(r"[a-z ]{1,9}", fullmatch=True), max_size=60),
    st.booleans(),
)
def test_a_tool_that_fails_is_refused_by_name(
    track: support.Track, fault: str, status: int, said: list[str], gate: bool
) -> None:
    """The one refusal under the leg's name, with the end of what gomu said."""
    environment = {}
    detail: list[str] = []
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        plant(root, {"a.go": "package p\n", mg.ADOPTION: ""})
        track(root)
        machine = Machine(packages(root, {"a.go": ""}), report=written_out([]))
        machine.said = "".join(f"{line}\n" for line in said)
        match fault:
            case "gomu":
                machine.status = status
                why = f"gomu exited {status}; the end of its output:"
                detail = said[-mg.SHOWN :]
            case "mute":
                machine.report = None
                why = "gomu exited 0 and wrote no report"
            case "go":
                machine.list_status = status
                why = f"go list exited {status}"
            case "line":
                machine.listed = "example.com/p\n"
                why = "go list named no directory: example.com/p"
            case "shard":
                named = data_free_shard(status)
                environment = {mg.SHARD: named}
                why = f"{mg.SHARD}={named!r} is not a shard (k/n, 1 <= k <= n)"
            case "nowhere":
                environment = {mg.SHARD: f"1/{status + 1}"}
                why = (
                    f"shard 1/{status + 1} judges nothing, and {mg.RESULTS} does"
                    " not say where to keep its report"
                )
            case _:
                machine.report = {"totalMutants": status, "results": []}
                why = (
                    "gomu's report does not read:"
                    f" gomu counted {status} mutants and reported 0"
                )
        ran = run(root, machine, ["gate"] if gate else [], {}, **environment)
    assert ran.status == 1
    # A shard's name is read before the leg has one of its own.
    label = TASK if fault == "shard" else LABEL
    assert ran.err == [f"{label}: {why}", *(f"  {line}" for line in detail)]


def data_free_shard(seed: int) -> str:
    """Spell a name that is no shard, one of the ways there are.

    Returns:
        The name.

    """
    return [f"{seed + 1}/{seed}", f"0/{seed}", f"{seed}", f"-1/{seed}"][seed % 4]


# What gomu's dry run says, and how many mutants that is.
@given(
    st.one_of(st.none(), st.integers(0, 200)),
    st.integers(1, 9),
    st.booleans(),
    st.booleans(),
)
def test_the_listing_starts_no_more_than_the_mutants_fill(
    track: support.Track, count: int | None, most: int, stale: bool, touched: bool
) -> None:
    """The count, a shard for every twenty, and an idle record where none is."""
    record = f"{mg.Mark.EQUIVALENT} conditional_binary 5 < <= zero is either"
    text = f"package p\n{record if stale else ''}\nx++\n"
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve() / "tree"
        root.mkdir()
        plant(root, {"a.go": text, mg.ADOPTION: ""})
        track(root)
        machine = Machine(packages(root, {"a.go": ""}))
        machine.said = "No mutants selected from changed lines\n"
        if count is not None:
            machine.said = f"Total: {count} mutant(s) across 1 file(s)\n"
        output = root.parent / "output"
        output.touch()
        added = {"a.go": [range(3, 4)]} if touched else {}
        ran = run(
            root, machine, ["listing", str(most)], added, GITHUB_OUTPUT=str(output)
        )
        pairs = dict(line.split("=") for line in output.read_text().splitlines())
    if stale and touched and not count:
        stood = f"a.go:2: {mg.Mark.EQUIVALENT} conditional_binary"
        why = "is stale: nothing survives at line 3 — delete it"
        assert (ran.status, ran.err) == (1, [f"{LABEL}: {stood} {why}"])
        assert pairs == {}
        return
    held = count or 0
    of = min(most, max(1, held // mutation_diff.SLICE)) if held else 0
    assert (ran.status, ran.err) == (0, [])
    assert pairs == {
        "count": str(held),
        "shards": json.dumps(list(range(1, of + 1))),
        "of": str(of),
    }


@given(st.from_regex(r"[a-zA-Z: \d]{0,20}", fullmatch=True))
@example(f"Total: {'9' * 5000} mutant(s) across 1 file(s)")
def test_a_dry_run_that_gives_no_count_is_refused(
    track: support.Track, said: str
) -> None:
    """Whatever else it says, it is no count of none."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        plant(root, {mg.ADOPTION: ""})
        track(root)
        ran = run(root, Machine("", said=f"{said}\n"), ["listing", "3"], {})
    assert (ran.status, ran.err) == (
        1,
        [f"{LABEL}: gomu's dry run says no total"],
    )


# --- what takes a mutant out of the count, and what no mutant is made of ---

IGNORED = {
    "": False,
    "  ": False,
    "# a comment": False,
    "  # one": False,
    "*_gen.go": True,
    " a/ ": True,
    "!b.go": True,
}
COMMENTED = {
    "\tx++": False,
    "\tx++ //gomu:ignore": True,
    "//gomu:ignore: why": True,
    "//gomu:ignored": False,
    "// gomu:ignore": False,
    "//gomu:ignore\tarithmetic": True,
}
FOLDERS = ["", "a/", "a/b/", "vendor/x/"]


@given(
    st.dictionaries(
        st.sampled_from(FOLDERS), st.lists(st.sampled_from(sorted(IGNORED)), max_size=4)
    ),
    st.dictionaries(
        st.sampled_from(FOLDERS),
        st.lists(st.sampled_from(sorted(COMMENTED)), max_size=4),
    ),
)
def test_each_line_that_leaves_a_mutant_out_is_named(
    track: support.Track, ignoring: dict[str, list[str]], go: dict[str, list[str]]
) -> None:
    """By its file and line, and the leg is red before it starts a tool."""
    files = {f"{at}{mg.ADOPTION}": lines for at, lines in ignoring.items()}
    files.setdefault(mg.ADOPTION, [])
    sources = {f"{at}x.go": lines for at, lines in go.items()}
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        root = Path(scratch).resolve()
        for path, lines in (files | sources).items():
            plant(root, {path: "".join(f"{line}\n" for line in lines)})
        track(root)
        patched.chdir(root)
        assert Counter(mg.patterns()) == Counter(
            f"{path}:{n}: {line}"
            for path, lines in files.items()
            for n, line in enumerate(lines, 1)
            if IGNORED[line]
        )
        assert Counter(mg.ignores()) == Counter(
            f"{path}:{n}"
            for path, lines in sources.items()
            for n, line in enumerate(lines, 1)
            if COMMENTED[line] and not path.startswith("vendor/")
        )
        named = [*mg.patterns(), *mg.ignores()]
        machine = Machine("", report=written_out([]))
        ran = run(root, machine, [])
    assert bool(machine.asked) == (not named)
    assert ran.status == 1
    heads = [line for line in ran.err if line.startswith(LABEL)]
    if named:
        assert len(heads) == len(named)


@given(
    st.lists(
        st.sampled_from([
            "// Code generated by x. DO NOT EDIT.",
            "// Code generated by x. DO NOT EDIT",
            " // Code generated by x. DO NOT EDIT.",
            "package p",
            "packages",
            "",
        ]),
        max_size=5,
    ),
    st.sampled_from(["\n", "\r\n"]),
)
def test_a_generated_file_is_marked_before_its_package(
    lines: list[str], end: str
) -> None:
    """Go's own line, exactly, and nothing after the clause counts."""
    until = lines.index("package p") if "package p" in lines else len(lines)
    want = "// Code generated by x. DO NOT EDIT." in lines[:until]
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "a.go"
        path.write_bytes(end.join(lines).encode())
        assert mg.generated(path) == want


# A column of more digits than any line has names no mutant (#3660).
@given(st.integers(10, 5000), MARK)
def test_a_column_no_line_has_names_no_mutant(digits: int, mark: mg.Mark) -> None:
    """The record is malformed, and never a traceback."""
    (record,) = mg.records_in("a.go", f"{mark} kind {'1' * digits} a b why")
    assert (record.kind, record.name) == ("kind", None)
