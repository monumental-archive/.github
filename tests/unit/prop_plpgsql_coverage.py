"""plpgsql_coverage.py's readings, on databases and reports nobody wrote.

The properties of `test_plpgsql_coverage.py`'s fixed rows (#3662), over
generated databases, documents and function sources:

- Round trip (T): what `collect` writes of a database `totals` reads, and
  the figures are the union of what any database ran over what it holds.
- Refusal (R): every reason a set of reports is no measurement is named,
  a client that cannot be started among them, and no answer and no report
  of any JSON ends otherwise. The teardown's call never fails for one.
- Invariance (V): a suppression is found on the line plpgsql_check counts,
  with the comment directly above it as its reason.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, launcher
from belt import plpgsql_coverage as pc
from tests.support.answering import Answer, Call, answering
from tests.support.prop_damaged import broken
from tests.support.prop_json import JSON

ON = st.sampled_from(["true", "ON", "yes", "1"])
OFF = st.sampled_from(["false", "off", "no", "0", "False"])
CHECK = st.sampled_from(["extra_warnings", "security_warnings", "fatal_errors"])


@st.composite
def options(draw: st.DrawFn) -> tuple[str, bool]:
    """Draw one options line's settings.

    Returns:
        The text, and whether it turns a check off.

    """
    settings: list[str] = []
    off = False
    for _ in range(draw(st.integers(0, 3))):
        quiet, on = draw(st.booleans()), draw(st.booleans())
        name = (
            draw(st.sampled_from(["without_warnings", "WITHOUT_WARNINGS"]))
            if quiet
            else draw(CHECK)
        )
        spaced = draw(st.sampled_from(["=", " = "]))
        settings.append(f"{name}{spaced}{draw(ON if on else OFF)}")
        off |= on == quiet
    return ", ".join(settings), off


@given(options())
def test_a_line_that_turns_a_check_off_suppresses(drawn: tuple[str, bool]) -> None:
    """A check set false, or every warning turned off."""
    text, off = drawn
    assert pc.suppresses(text) == off


# A body's lines.
CODE = st.sampled_from(["BEGIN", "  RETURN 1;", "", "END"])
REASON = st.sampled_from(["-- the reason", "  --  the reason  "])
NO_REASON = st.sampled_from(["--", "-- @plpgsql_check_options: x = true", "RETURN 1;"])


@given(st.lists(st.one_of(CODE, REASON, NO_REASON, options()), max_size=7))
def test_a_suppression_is_found_on_its_line_with_its_reason(
    lines: list[str | tuple[str, bool]],
) -> None:
    """As plpgsql_check numbers a source, the first line 1."""
    written = [
        line if isinstance(line, str) else f"-- @plpgsql_check_options: {line[0]}"
        for line in lines
    ]
    want = [
        pc.Suppression(
            at + 1,
            line[0].strip(),
            "the reason" if at and "the reason" in str(lines[at - 1]) else None,
        )
        for at, line in enumerate(lines)
        if not isinstance(line, str) and line[1]
    ]
    assert list(pc.suppressions_in("\n".join(written))) == want


@dataclass(frozen=True)
class Function:
    """One function of the schema: its statements and its branches."""

    name: str
    statements: int
    branches: tuple[tuple[int, int], ...]


@st.composite
def function(draw: st.DrawFn, name: str) -> Function:
    """Draw one function.

    Returns:
        The function.

    """
    statements = draw(st.integers(1, 5))
    places = st.tuples(st.integers(1, statements), st.integers(1, 3))
    return Function(
        name, statements, tuple(sorted(draw(st.frozensets(places, max_size=4))))
    )


@dataclass(frozen=True)
class Database:
    """One test database: what ran in it, and what else it answers."""

    ran: dict[str, frozenset[int]]
    taken: dict[str, frozenset[tuple[int, int]]]
    profiler: str = "on"
    preload: str = "plpgsql, plpgsql_check"
    # A function the extension cannot read, one with a finding, and one whose
    # suppression has a reason or none; "" where there is none.
    error: str = ""
    finding: str = ""
    source: str = "BEGIN END"
    # How the client ends: started and answering, failing, or not started.
    client: str = "answers"

    def answer(self, schema: list[Function]) -> bytes:
        """Write the database's one document.

        Returns:
            Its JSON.

        """
        listed: list[dict[str, object]] = [
            {
                "function": f.name,
                "statement_count": f.statements,
                "ran": sorted(self.ran[f.name]),
                "branches": [
                    {
                        "stmtid": s,
                        "branch_num": n,
                        "exec_count": int((s, n) in self.taken[f.name]),
                    }
                    for s, n in f.branches
                ],
                "findings": [{"line": None, "level": "error", "message": self.finding}]
                if self.finding
                else [],
                "source": self.source,
            }
            for f in schema
        ]
        if self.error:
            listed.append({"function": "public.lost()", "error": self.error})
        document = {
            "profiler": self.profiler,
            "preload": self.preload,
            "functions": listed,
        }
        return json.dumps(document).encode()


SUPPRESSED = "-- @plpgsql_check_options: x = false"


@st.composite
def suite(draw: st.DrawFn) -> tuple[list[Function], list[Database]]:
    """Draw a schema and the databases a suite tore down.

    Returns:
        The functions, and what each database answers.

    """
    schema = [
        draw(function(name))
        for name in draw(st.sampled_from([[], ["f()"], ["f()", "g()"]]))
    ]
    databases: list[Database] = []
    fault = draw(
        st.sampled_from([
            {},
            {},
            {},
            {"profiler": "off"},
            {"preload": "plpgsql"},
            {"error": "cache lookup failed"},
            {"finding": "unused variable"},
            {"source": SUPPRESSED},
            {"source": f"-- why\n{SUPPRESSED}"},
            {"source": "differs"},
            {"client": "fails"},
            {"client": "is not there"},
            {"client": "is no program"},
        ])
    )
    least = 2 if fault == {"source": "differs"} else 0
    for _ in range(draw(st.integers(least, 3))):
        ran = {
            f.name: draw(st.frozensets(st.integers(1, f.statements))) for f in schema
        }
        taken = {
            f.name: frozenset(b for b in f.branches if draw(st.booleans()))
            for f in schema
        }
        one = Database(ran, taken, **fault)
        if one.source == "differs":
            one = replace(one, source=f"body {len(databases)}")
        databases.append(one)
    return schema, databases


def reasons(schema: list[Function], databases: list[Database]) -> list[str]:
    """Name what makes a suite's reports no measurement.

    Returns:
        Words of each reason, one for each kind that holds.

    """
    if not databases:
        return ["wrote no report"]
    one = databases[0]
    unread = {
        "fails": "the teardown's collection failed: psql: no",
        "is not there": "psql is not on PATH",
        "is no program": "Permission denied",
    }
    if one.client in unread:
        return [unread[one.client]]
    out = [
        words
        for holds, words in (
            (one.profiler != "on", "plpgsql_check.profiler is 'off'"),
            ("check" not in one.preload, "is not in shared_preload_libraries"),
            (one.error, "cannot read public.lost(): cache lookup failed"),
            (one.finding and schema, "line -: error: unused variable"),
            (one.source == SUPPRESSED and schema, "has no reason"),
        )
        if holds
    ]
    if len({d.source for d in databases}) > 1:
        out += [f"{f.name}: its body differs between the databases" for f in schema]
        if schema:
            return out
    return out or [
        f"{f.name}: none of its {f.statements} statements ran"
        for f in schema
        if not any(d.ran[f.name] for d in databases)
    ]


ONE = Function("f()", 1, ())
RAN = Database({"f()": frozenset({1})}, {"f()": frozenset()})


@given(suite())
@example(([ONE], [replace(RAN, profiler="off")]))
@example(([ONE], [replace(RAN, preload="plpgsql")]))
@example(([ONE], [replace(RAN, error="cache lookup failed")]))
@example(([ONE], [replace(RAN, client="fails")]))
@example(([ONE], [replace(RAN, finding="unused variable")]))
@example(([ONE], [replace(RAN, source=SUPPRESSED)]))
@example(([ONE], [replace(RAN, source="1"), replace(RAN, source="2")]))
def test_the_figures_are_the_union_of_the_databases(
    drawn: tuple[list[Function], list[Database]],
) -> None:
    """Both legs from every report together, or each reason there is none."""
    schema, databases = drawn
    asked = iter(databases)

    def answer(call: Call) -> Answer:
        assert call.argv[0] == "psql"
        assert call.after("-d") == "postgres://stub"
        one = next(asked)
        if one.client == "is not there":
            raise FileNotFoundError(2, "No such file or directory", "psql")
        if one.client == "is no program":
            raise PermissionError(13, "Permission denied", "psql")
        if one.client == "fails":
            return Answer(2, err=b"psql: no\n")
        return Answer(out=one.answer(schema))

    with tempfile.TemporaryDirectory() as scratch:
        reports = Path(scratch, "reports")
        with answering(answer, ORG_PLPGSQL_COVERAGE=str(reports)) as tools:
            for _ in databases:
                assert pc.main(["collect", "postgres://stub"]) == 0
            status = launcher.ended(lambda: pc.main(["totals", "leg", str(reports)]))
    why = reasons(schema, databases)
    assert status == int(bool(why)), tools.err
    for words in why:
        assert words in tools.err
    if why or not schema:
        assert not tools.out
        return
    ran = sum(
        len(frozenset[int]().union(*(d.ran[f.name] for d in databases))) for f in schema
    )
    taken = sum(
        len(frozenset[tuple[int, int]]().union(*(d.taken[f.name] for d in databases)))
        for f in schema
    )
    branches = sum(len(f.branches) for f in schema)
    legs = [f"plpgsql {pc.percent(ran, sum(f.statements for f in schema))}"]
    legs += [f"plpgsql-branches {pc.percent(taken, branches)}"] if branches else []
    assert tools.out.splitlines() == legs
    assert ("suppresses `x = false` — why" in tools.err) == (
        databases[0].source.startswith("-- why")
    )


# A document both readers accept: a database's answer and a report's are one
# shape, but for `suppressions`, which the first reads from the source.
WHOLE: dict[str, object] = {
    "profiler": "on",
    "preload": "plpgsql_check",
    "functions": [
        {
            "function": "f()",
            "statement_count": 3,
            "ran": [1, 3],
            "branches": [
                {"stmtid": 1, "branch_num": 1, "exec_count": 2},
                {"stmtid": 1, "branch_num": 2, "exec_count": 0},
            ],
            "source": "BEGIN END",
            "findings": [{"line": 1, "level": "error", "message": "no"}],
            "suppressions": [{"line": 2, "options": "x = false", "reason": "why"}],
        },
        {"function": "g()", "error": "cache lookup failed"},
    ],
}
DOCUMENT = st.one_of(JSON, broken(WHOLE), broken(WHOLE), broken(WHOLE))


@given(DOCUMENT)
def test_any_answer_is_a_report_or_its_failure(document: object) -> None:
    """The teardown writes what it was told, or why it could not be read."""
    with answering(lambda _: Answer(out=json.dumps(document).encode())):
        read = pc.gather(pc.PSQL, "postgres://stub")
    if isinstance(read, pc.Failed):
        assert read.error.startswith("unreadable answer from the database: ")
    written, said = None, ""
    try:
        written = pc.decode(decoded.load_json(pc.encode(read).encode()))
    except pc.NotAReportError as refused:
        said = str(refused)
    # The reader refuses an id past the count, which a database never names.
    assert written == read or "names a statement past 'statement_count'" in said


@given(
    text=st.one_of(DOCUMENT.map(json.dumps), st.text(max_size=8)),
    directory=st.booleans(),
)
def test_any_report_is_read_or_refused_by_name(
    *,
    text: str,
    directory: bool,
) -> None:
    """Named by its file, or its own reasons, or a figure: never a traceback."""
    with tempfile.TemporaryDirectory() as scratch:
        (Path(scratch) / "database-1.json").write_text(text, errors="surrogatepass")
        (Path(scratch) / "notes.txt").write_text("not a report")
        named = scratch if directory else f"{scratch}/database-1.json"
        with answering(lambda _: Answer()) as tools:
            status = launcher.ended(lambda: pc.main(["totals", "leg", named]))
    answered = bool(tools.out) or "holds no PL/pgSQL function" in tools.err
    assert status == int(not answered)
