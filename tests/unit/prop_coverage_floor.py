"""coverage_floor.py's derived floor, on measurements nobody wrote down.

The properties of `test_coverage_floor.py`'s fixed rows (#1548), over
generated measurements, provenances and floor files:

- Round trip (T): a rendered file parses back to the record that
  rendered it: each leg's measurement quantised, its floor that
  measurement minus the band (never below 0, never above the cap,
  #1786), the provenance, and the gate's legs in order (#2143).
- Idempotence (I): quantising twice is quantising once, and never
  rounds up.
- Invariance (V): no floor falls: a write over a derived file refuses,
  leaving it byte for byte, exactly when a leg's measurement is below
  that leg's floor, and otherwise writes every floor no lower than the
  one it replaced.
- Invariance (V): over any recorded legs and any measured ones, a
  derivation is refused exactly where a leg falls or a recorded one is
  neither measured nor dropped, naming each and writing nothing; else a
  leg that joins is written, a dropped one leaves, and one read off the
  gate and not measured is carried as it stands (#3662).
- Refusal (R): an audit holds its leg where its figure is a percentage at
  or above the floor, and refuses any other output (#3662).
- Invariance (V): the plan is refused exactly where a recorded leg's job
  is not planned, or the majors are no matrix (#3662).
- Refusal (R): `parse` and `legs` read any text and answer with a
  record or their own problems, never a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import io
import json
import re
import tempfile
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import coverage_floor as cf
from belt import decoded, findings, launcher, pgrx_postgres
from tests.support.answering import Answer, answering
from tests.support.prop_json import JSON

PERCENT = st.decimals(min_value=0, max_value=100, allow_nan=False, places=None)
# A provenance is one line of text: no line breaks of any kind.
PROVENANCE = (
    st
    .text(
        st.characters(blacklist_categories=("Cc", "Cs", "Zl", "Zp")),
        min_size=1,
        max_size=30,
    )
    .map(str.strip)
    .filter(bool)
)
# A measurement: at least one leg the gate measures, and any read off it.
LEGS = st.dictionaries(
    st.sampled_from(["go", "rust", "python", "python-branches", "plpgsql"]),
    PERCENT,
    min_size=1,
    max_size=3,
)
APART = st.dictionaries(st.sampled_from(tuple(cf.SEPARATE)), PERCENT, max_size=1)
NO_LEG: dict[str, Decimal] = {}
SMALL_LEG: dict[str, Decimal] = {"rust-branches": Decimal("0.05")}
FLOAT_LEG: dict[str, Decimal] = {"python": Decimal("61.53846153846154")}
TINY_LEG: dict[str, Decimal] = {"go": Decimal("1.99")}


def floor(measured: Decimal) -> Decimal:
    """Derive a floor from a measurement, as the law states it.

    Returns:
        The quantised measurement minus the band, never below zero and
        never above the cap.

    """
    return min(cf.FLOOR_CAP, max(cf.FLOOR_MIN, cf.quantise(measured) - cf.BAND))


# A rendered file reads back as what rendered it.
@given(LEGS, PROVENANCE, APART)
@example(FLOAT_LEG, "v1.0.0", NO_LEG)
@example(TINY_LEG, "x: y", SMALL_LEG)
def test_render_then_parse(
    gate: dict[str, Decimal], provenance: str, apart: dict[str, Decimal]
) -> None:
    """Each leg's floor and measurement, and the provenance, come back."""
    measured = gate | apart
    floors = {leg: cf.fresh(m) for leg, m in measured.items()}
    record, problems = cf.parse(cf.render(floors, provenance))
    assert problems == []
    if record is None:
        pytest.fail("a rendered file did not read back")
    assert record.derived == provenance
    named: tuple[str, ...] = tuple(gate)
    assert record.legs == named
    want = {leg: cf.Held(floor(m), cf.quantise(m), None) for leg, m in measured.items()}
    assert record.floors == want


# One decimal place, rounded down, stable.
@given(PERCENT)
@example(
    Decimal("12.4999999999999999999999999999950907152865081376266506282146775419773")
)
def test_twice_is_once_and_never_up(value: Decimal) -> None:
    """Idempotent, a lower bound, within one step.

    The step is held by comparison, which Decimal does exactly, never
    by `value - once`: that subtraction rounds to the context's 28
    digits, and for the example above returns exactly 0.1 where the
    true gap is just under it (#1555, audit seed 2849470511876116666).
    """
    once = cf.quantise(value)
    assert cf.quantise(once) == once
    assert once <= value
    assert value < once + cf.STEP


# No floor falls, and the release holds the gate's line.
@given(PERCENT, PERCENT, PERCENT, PERCENT, PROVENANCE)
@example(Decimal(50), Decimal(80), Decimal("51.99"), Decimal(80), "x")
@example(Decimal(50), Decimal(80), Decimal(52), Decimal("77.9"), "x")
@example(Decimal(50), Decimal(80), Decimal("47.99"), Decimal(90), "x")
@example(Decimal("94.3"), Decimal(80), Decimal("94.2"), Decimal(80), "x")
def test_refuses_unchanged_or_rises(
    first: Decimal,
    other: Decimal,
    second: Decimal,
    other_second: Decimal,
    provenance: str,
) -> None:
    """Refused: the file is untouched. Written: no floor is lower."""
    before_floors = {"go": cf.fresh(first), "rust": cf.fresh(other)}
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / ".coverage-floor"
        before = cf.render(before_floors, provenance)
        path.write_text(before)
        record, _ = cf.parse(before)
        if record is None:
            pytest.fail("a rendered file did not read back")
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            status = launcher.ended(
                lambda: cf.derive(
                    path, record, f"go {second}\nrust {other_second}\n", provenance
                )
            )
        after = path.read_text()
    falls = cf.quantise(second) < floor(first) or cf.quantise(other_second) < floor(
        other
    )
    assert bool(status) == falls
    if status:
        assert after == before
    else:
        written, _ = cf.parse(after)
        if written is None:
            pytest.fail("the written file did not read back")
        for leg, held in before_floors.items():
            assert written.floors[leg].floor >= held.floor


# What a file can record and a run can measure, whichever job's each is.
HELD = st.one_of(
    PERCENT.map(cf.fresh),
    st.builds(
        cf.Held,
        st.decimals(0, 90, allow_nan=False, places=1),
        st.none(),
        st.just("a reason"),
    ),
)
GATE = ("go", "rust", "python", "plpgsql")
ANY_LEG = st.sampled_from([*GATE, *cf.SEPARATE])


# A leg joins, is measured again, is dropped, is lost, or is another job's.
@given(
    st.dictionaries(ANY_LEG, HELD, max_size=4),
    st.dictionaries(ANY_LEG, PERCENT, max_size=5),
    st.frozensets(st.sampled_from(GATE)),
)
@example(
    {"go": cf.Held(Decimal(50), None, "a reason")}, {"go": Decimal(51)}, frozenset()
)
def test_each_leg_is_written_carried_dropped_or_named(
    recorded: dict[str, cf.Held],
    measured: dict[str, Decimal],
    dropped: frozenset[str],
) -> None:
    """Every leg on either side is accounted for, or the file is untouched."""
    held = {"typescript": cf.fresh(Decimal(50))} | recorded
    figures = {"typescript": Decimal(50)} | measured
    before = cf.render(held, "v1") + "".join(
        f"# dropped: {leg} why\n" for leg in dropped
    )
    record, problems = cf.parse(before)
    if record is None:
        pytest.fail(f"the planted file did not read: {problems}")
    fell = {
        leg
        for leg, figure in figures.items()
        if leg in held and cf.quantise(figure) < held[leg].floor
    }
    lost = {
        leg
        for leg in held
        if leg not in figures and leg not in dropped and not cf.apart(leg)
    }
    source = "".join(f"{leg} {figure:f}\n" for leg, figure in figures.items())
    with (
        tempfile.TemporaryDirectory() as scratch,
        answering(lambda _: Answer()) as tools,
    ):
        path = Path(scratch) / ".coverage-floor"
        path.write_text(before)
        status = launcher.ended(lambda: cf.derive(path, record, source, "v2"))
        after = path.read_text()
    assert status == int(bool(fell or lost))
    if status:
        assert after == before
        assert set(re.findall(r"(\S+): measured \S+% is below", tools.err)) == fell
        assert set(re.findall(r"the floor records (\S+) and", tools.err)) == lost
        return
    written, problems = cf.parse(after)
    if written is None:
        pytest.fail(f"the written file did not read: {problems}")
    fresh = {leg: cf.fresh(figure) for leg, figure in figures.items()}
    rose = {
        leg: new
        for leg, new in fresh.items()
        if leg not in held or new.floor >= held[leg].floor
    }
    kept = {leg: old for leg, old in held.items() if leg in figures or cf.apart(leg)}
    assert written.floors == kept | rose
    assert written.legs == tuple(leg for leg in figures if not cf.apart(leg))
    assert written.derived == ("v2" if rose else "v1")


# The apart legs alone are no measurement of the gate's.
@given(st.dictionaries(st.sampled_from(tuple(cf.SEPARATE)), PERCENT))
def test_a_measurement_with_no_leg_of_the_gates_is_refused(
    measured: dict[str, Decimal],
) -> None:
    """Nothing measured, or only what the gate never measures."""
    source = "".join(f"{leg} {figure:f}\n" for leg, figure in measured.items())
    with pytest.raises(findings.RefusedError, match="no leg was measured"):
        cf.measurement(source)


PRINTED = st.one_of(
    st.text(max_size=8),
    st.builds(
        "{} {}".format,
        st.sampled_from(["go-branches", "go-branches", "rust-branches"]),
        st.one_of(
            PERCENT.map("{:f}".format),
            st.sampled_from(["", "nan", "160", "-1", "1e999999", "84%"]),
        ),
    ),
)


@given(st.lists(PRINTED, max_size=2), PERCENT)
@example(["go-branches 160"], Decimal(50))
def test_an_audit_holds_a_percentage_of_its_own_leg(
    printed: list[str], floor_held: Decimal
) -> None:
    """Held at or above its floor; below it, or no figure, red."""
    words = [word for line in printed for word in line.split()]
    stated = words[1] if len(words) > 1 and words[0] == "go-branches" else ""
    figure = cf.percent(stated)
    with answering(lambda _: Answer()) as tools:
        status = launcher.ended(
            lambda: cf.audited("go-branches", floor_held, lambda: printed)
        )
    if figure is None:
        assert "printed no go-branches figure" in tools.err
    elif figure < floor_held:
        assert f"{stated}% is below its derived floor" in tools.err
    else:
        assert (status, tools.err) == (0, "")
        assert f"go-branches holds its floor {floor_held} ({stated}%)" in tools.out
        return
    assert (status, tools.out) == (1, "")


PGRX = st.sampled_from([
    "pgrx-pg17",
    "pgrx-pg18",
    "pgrx-pg08",
    "pgrx-pg",
    "pgrx-pg17-x",
])
MAJORS = st.lists(st.integers(16, 19), max_size=3)


def matrix(majors: list[int]) -> str:
    """Write the plan's matrix as `mise run --matrix-json` prints it.

    Returns:
        The JSON.

    """
    cells = [{pgrx_postgres.PACKAGE: f"{major}.1.0"} for major in majors]
    return json.dumps({"include": cells} if cells else [])


@given(
    st.lists(st.one_of(st.sampled_from(GATE), PGRX), unique=True, max_size=4),
    st.frozensets(PGRX),
    MAJORS,
    st.one_of(st.none(), JSON.map(json.dumps), st.just("[")),
    st.sampled_from(["held", "held", "none", "off its law"]),
)
def test_a_plan_owns_every_recorded_leg(
    named: list[str],
    dropped: frozenset[str],
    majors: list[int],
    other: str | None,
    file: str,
) -> None:
    """Each leg no planned job owns is named; the majors and the floor, too."""
    legs = named or ["go"]
    text = cf.render({leg: cf.fresh(Decimal(50)) for leg in legs}, "v1")
    text += "".join(f"# dropped: {leg} why\n" for leg in dropped)
    if file == "off its law":
        text = text.replace(" 48.0", " 47.0")
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
        answering(lambda _: Answer()) as tools,
    ):
        patched.chdir(scratch)
        if file != "none":
            Path(cf.DEFAULT_PATH).write_text(text)
        plan = matrix(majors) if other is None else other
        status = launcher.ended(lambda: cf.main(["planned", f"--majors-json={plan}"]))
    unread = other is not None and other != "[]"
    planned = set() if other is not None else set(majors)
    orphaned = [
        leg
        for leg in legs
        if (found := re.fullmatch(r"pgrx-pg([1-9][0-9]*)", leg))
        and int(found[1]) not in planned
        and leg not in dropped
    ]
    law = file == "off its law"
    assert ("disagrees with its own record" in tools.err) == law
    assert ("are not a matrix of Postgres versions" in tools.err) == unread
    if unread or law or file == "none":
        assert status == int(unread or law)
        return
    assert status == int(bool(orphaned))
    assert re.findall(r"the floor records (\S+),", tools.err) == orphaned


# Any file is read or refused by its own problems.
@given(
    st.one_of(
        st.text(max_size=200),
        st.lists(
            st.sampled_from([
                "# band: 2",
                "# derived: x",
                "# legs: go",
                "# legs: go go",
                "# go measured: 50.0",
                "go 48.0",
                "# go reset: why",
                "# rust-branches measured: 9",
                "rust-branches 7",
                "48.0",
                "go nan",
                "go 1e999999",
                "-1",
                "rust-branches",
                "# dropped: go",
            ]),
            max_size=8,
        ).map("\n".join),
    )
)
@example("rust-branches\n# band: 2\n48\n")
@example("# band: 2\n# legs: go\n# go measured: 50.0\ngo 48.0\n")
def test_parse_answers_any_text(text: str) -> None:
    """A record, or None with at least one problem."""
    record, problems = cf.parse(text)
    if record is None:
        assert problems
    else:
        assert problems == []


@given(st.text(max_size=200))
def test_legs_answers_any_text(text: str) -> None:
    """Every non-blank line is a leg or a problem."""
    measured, problems = cf.legs(text)
    lines = [line for line in decoded.lines(text) if line.strip()]
    assert len(measured) + len(problems) == len(lines)
