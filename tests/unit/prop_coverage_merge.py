"""coverage_merge.py's reader and its gathering, on reports nobody wrote down.

The properties of `test_coverage_merge.py`'s fixed rows (#3662), over
generated tracefiles and generated rows' directories:

- Invariance (V): `read_lcov` gives each file's lines and branches the
  hits the report states for them, however often it states one; what it
  writes reads back the same; and a merge in either order is one report,
  whose summary counts what was hit in either.
- Invariance (V): a report's figure is its lines hit over those found, by
  its own totals, or a refusal that names the total that is no number.
- Refusal (R): a report of any text is read, or refused by the record
  that is none, and never ends otherwise.
- Invariance (V): over any rows, every report a row left is in the run's
  directory with its bytes, every report merged, and the command is red
  exactly where one name was given two contents, the first kept.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import coverage_merge as cm
from belt import decoded, launcher
from tests.support.answering import Answer, answering
from tests.support.prop_lcov import JUNK, TRACEFILES, Tracefile


def hits(report: Tracefile) -> cm.Lcov:
    """Say what a report states, in the reader's shape.

    Returns:
        Each file's hits.

    """
    return {
        source: (lines, report.branches[source])
        for source, lines in report.lines.items()
    }


@given(TRACEFILES)
def test_a_report_reads_as_it_states_and_writes_back(report: Tracefile) -> None:
    """Each hit counted, and the written report is the one read."""
    read = cm.read_lcov(report.text)
    assert read == hits(report)
    assert cm.read_lcov(cm.write_lcov(read)) == read


@given(TRACEFILES, TRACEFILES)
def test_a_merge_is_the_union_in_either_order(one: Tracefile, two: Tracefile) -> None:
    """One report after the other in a file is the two merged."""
    merged = cm.read_lcov(one.text)
    cm.merge_lcov(merged, cm.read_lcov(two.text))
    other = cm.read_lcov(two.text)
    cm.merge_lcov(other, cm.read_lcov(one.text))
    assert merged == other == cm.read_lcov(one.text + two.text)
    found = {(s, n) for r in (one, two) for s, ls in r.lines.items() for n in ls}
    hit = {
        (s, n)
        for r in (one, two)
        for s, ls in r.lines.items()
        for n, h in ls.items()
        if h
    }
    totals = decoded.as_object(cm.summary(merged)["total"], "total")
    assert totals["lines"] == {
        "total": len(found),
        "covered": len(hit),
        "pct": cm.percent(len(hit), len(found)),
    }


# A report no tool here is known to write: read, or named.
@given(st.lists(st.one_of(st.just("SF:a"), JUNK), max_size=6))
@example(["SF:a", "DA:x,1"])
@example(["SF:a", "BRDA:1,0"])
@example(["SF:a", "DA:1,inf"])
@example(["SF:a", "BRDA:x,0,0,1"])
@example(["SF:a\r"])
def test_any_text_is_read_or_refused_by_its_record(lines: list[str]) -> None:
    """The refusal quotes a line of the report, and what is read can be written."""
    text = "\n".join(lines)
    read, said = None, ""
    try:
        read = cm.read_lcov(text)
    except decoded.UndecodableError as refused:
        said = str(refused)
    if read is None:
        quoted = [f"{line!r} is not an lcov " for line in decoded.lines(text)]
        assert any(said.startswith(line) for line in quoted)
    else:
        assert cm.read_lcov(cm.write_lcov(read)) == read


@given(TRACEFILES, JUNK, st.sampled_from(["there", "there", "none", "bytes"]))
@example(Tracefile("LF:4\nLH:1\n", {}, {}), "LF:²", "there")
@example(Tracefile("", {}, {}), "LF:x\r\r\n", "there")
def test_a_reports_figure_is_every_total_or_its_refusal(
    report: Tracefile, junk: str, how: str
) -> None:
    """Lines hit of those found, and a total that is no number named."""
    text = f"{report.text}{junk}"
    # As a file is read: its line ends folded, then its lines.
    read = decoded.lines(decoded.load_text(text.encode()))
    stated = [line.partition(":") for line in read]
    counts = {"LF": 0, "LH": 0}
    wrong = ""
    for record, _, value in stated:
        if record not in counts:
            continue
        if value.strip().isdecimal() and len(value.strip()) <= 20:
            counts[record] += int(value)
        else:
            wrong = wrong or repr(f"{record}:{value}")
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch, "lcov.info")
        if how != "none":
            path.write_bytes(b"\xff" if how == "bytes" else text.encode())
        if how == "none":
            assert not cm.lines_percent(path)
        elif how == "bytes" or wrong:
            with pytest.raises(decoded.UndecodableError) as refused:
                cm.lines_percent(path)
            assert refused.value.subject == str(path)
            assert str(refused.value).startswith(
                "not UTF-8" if how == "bytes" else wrong
            )
        else:
            found, hit = counts["LF"], counts["LH"]
            assert cm.lines_percent(path) == (
                f"{hit * 100 / found:.16g}" if found else ""
            )


# No report: PL/pgSQL's stand in their directory itself.
NESTED = "plpgsql-coverage/deeper/db.json"
BYTES = st.sampled_from([b"", b"a", b"b"])
SIDE_BY_SIDE = st.dictionaries(
    st.sampled_from([
        "coverage.rc",
        "python/.coverage.h.1",
        "python/.coverage.h.2",
        "go/covmeta.x",
        "go/covcounters.x.1",
        "plpgsql-coverage/db.json",
        "plpgsql-coverage/r0.json",
        NESTED,
        "plpgsql-coverage.json",
        "rust/marker",
    ]),
    BYTES,
    max_size=6,
)
REPORTS = st.dictionaries(
    st.sampled_from([
        "rust-lcov.info",
        "typescript/one/lcov.info",
        "typescript/two/lcov.info",
    ]),
    st.one_of(TRACEFILES, st.just(b"SF:a\nDA:x,1\n"), st.just(b"\xff")),
    max_size=3,
)
ROWS = st.lists(st.tuples(SIDE_BY_SIDE, REPORTS), max_size=3)


def written(path: Path, content: bytes) -> None:
    """Write a file, its directory made."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def places(row: str, name: str) -> list[str]:
    """Say where one row's file goes in the run's directory.

    Returns:
        Its names there: none for a marker, whose directory alone is kept,
        nor for a file below the PL/pgSQL reports.

    """
    if name in {"rust/marker", NESTED}:
        return []
    return (
        [f"plpgsql-coverage/{row}.json"] if name == "plpgsql-coverage.json" else [name]
    )


def expected(
    rows: list[tuple[dict[str, bytes], dict[str, Tracefile | bytes]]],
    held: dict[str, bytes],
) -> tuple[dict[str, bytes], bool]:
    """Say what the run's directory holds after a gathering, by the rule.

    Returns:
        Each file placed as it was, and whether a name had two contents.

    """
    # In the order the command gathers: every row's Python and Go, then
    # every row's PL/pgSQL directory, then the single reports.
    kinds = (
        ("coverage.rc", "python/", "go/"),
        ("plpgsql-coverage/",),
        ("plpgsql-coverage.json",),
    )
    out, clashed = dict(held), False
    for kind in kinds:
        for index, (files, _) in enumerate(rows):
            for name, content in files.items():
                for place in places(f"r{index}", name) if name.startswith(kind) else []:
                    clashed |= out.setdefault(place, content) != content
    singles = [
        files["plpgsql-coverage.json"]
        for files, _ in rows
        if "plpgsql-coverage.json" in files
    ]
    directories = any(
        n.startswith("plpgsql-coverage/") for files, _ in rows for n in files
    )
    if len(singles) == 1 and not directories:
        clashed |= out.setdefault("plpgsql-coverage.json", singles[0]) != singles[0]
    return out, clashed


SINGLE = {"plpgsql-coverage.json": b"a"}


@given(rows=ROWS, held=SIDE_BY_SIDE, arrived=st.booleans())
@example(rows=[(SINGLE, {})], held={}, arrived=True)
@example(rows=[({NESTED: b"a"}, {})], held={}, arrived=True)
@example(
    rows=[(SINGLE | {"plpgsql-coverage/r0.json": b"b"}, {})], held={}, arrived=True
)
def test_every_file_a_row_left_is_gathered_or_named(
    *,
    rows: list[tuple[dict[str, bytes], dict[str, Tracefile | bytes]]],
    held: dict[str, bytes],
    arrived: bool,
) -> None:
    """Red for a name with two contents or a report that is none, else whole."""
    with tempfile.TemporaryDirectory() as scratch:
        base, run = Path(scratch) / "rows", Path(scratch) / "run"
        for name, content in held.items():
            written(run / name, content)
        for index, (files, reports) in enumerate(rows if arrived else []):
            (base / f"r{index}").mkdir(parents=True)
            for name, content in files.items():
                written(base / f"r{index}" / name, content)
            for name, report in reports.items():
                text = report.text.encode() if isinstance(report, Tracefile) else report
                written(base / f"r{index}" / name, text)
        with answering(lambda _: Answer()) as tools:
            status = launcher.ended(lambda: cm.main([str(base), str(run)]))
        came = rows if arrived else []
        unread = [
            r for _, reports in came for r in reports.values() if isinstance(r, bytes)
        ]
        if unread:
            assert status == 1
            assert f"{base}/r" in tools.err
            return
        want, clashed = expected(came, held)
        assert status == int(clashed)
        assert (f"{len(came)} row(s) gathered" in tools.out) != clashed
        for name, content in want.items():
            assert (run / name).read_bytes() == content
        assert (run / NESTED).exists() == (NESTED in held)
        for name in {name for _, reports in came for name in reports}:
            both = [r[name] for _, r in came if name in r]
            stated = "".join(r.text for r in both if isinstance(r, Tracefile))
            assert cm.read_lcov((run / name).read_text()) == cm.read_lcov(stated)
        left = {name for files, reports in came for name in (*files, *reports)}
        rust = {"rust/marker", "rust-lcov.info"}
        assert (run / "rust").is_dir() == bool(left & rust or "rust/marker" in held)
