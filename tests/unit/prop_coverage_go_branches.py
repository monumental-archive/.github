"""coverage_go_branches.py's figure, on what go and gobco may print.

The properties of `test_coverage_go_branches.py`'s fixed rows (#3662):

- Refusal (R): `count` reads the one condition count of a report, and
  refuses a report of any text that holds none, several or another shape.
- Invariance (V): the command measures every package go lists, once, in
  its own directory, and answers by the figure of them together: 0 at or
  above the floor, red below it, and red by name for a list or a suite
  that failed and for nothing counted.
- Invariance (V): it skips with nothing started but git where no go.mod
  is tracked or the floor has no line for the leg.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re
import tempfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import coverage_floor, findings, go_toolchain, launcher
from belt import coverage_go_branches as cg
from tests.support import git_lists
from tests.support.answering import Answer, Call, answering

LINE = st.sampled_from([
    "ok  \texample/a\t0.1s",
    "Condition coverage: 5/8",
    "Condition coverage: 0/0",
    "Condition coverage:",
    "Condition coverage: five/8",
    "Condition coverage: \N{ARABIC-INDIC DIGIT FIVE}/8",
    "Condition coverage: 5/8 more",
    "a.go:3:5: condition coverage: 1/2",
    "",
])
ONE = re.compile(r"\s*Condition\s+coverage:\s+([0-9]+)/([0-9]+)(\s.*)?")


@given(st.lists(st.one_of(LINE, st.text(max_size=12)), max_size=4))
@example([f"Condition coverage: {'9' * 5000}/1"])
def test_one_count_is_read_and_any_other_report_refused(lines: list[str]) -> None:
    """The count, or a refusal that names where it was looked for."""
    stated = [line for line in lines if line.split()[:2] == ["Condition", "coverage:"]]
    found = ONE.fullmatch(stated[0]) if len(stated) == 1 else None
    if found is None or len(found[1]) > 20:
        with pytest.raises(findings.RefusedError, match="no condition count in pkg"):
            cg.count("pkg", "\n".join(lines))
    else:
        assert cg.count("pkg", "\n".join(lines)) == (int(found[1]), int(found[2]))


@dataclass(frozen=True)
class Package:
    """What gobco says of one package: its conditions, taken and all, and its end."""

    taken: int
    conditions: int
    status: int


@st.composite
def package(draw: st.DrawFn) -> Package:
    """Draw one package, its suite passing more often than not.

    Returns:
        The package.

    """
    conditions = draw(st.integers(0, 40))
    status = draw(st.sampled_from([0, 0, 0, 0, 1]))
    return Package(draw(st.integers(0, conditions)), conditions, status)


@given(
    st.lists(package(), max_size=4),
    st.sampled_from([0, 0, 0, 3]),
    st.one_of(st.none(), st.decimals(0, 100, allow_nan=False)),
    st.sampled_from([0, 0, 0, 1]),
)
def test_the_command_answers_by_the_figure(
    packages: list[Package], listed: int, measured: Decimal | None, untracked: int
) -> None:
    """Skipped, held, below, or refused, each by what decided it."""
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        here = Path(scratch).resolve()
        patched.chdir(here)
        for index in range(len(packages)):
            (here / f"p{index}").mkdir()
        legs = {"go": Decimal(90)} | ({} if measured is None else {cg.LEG: measured})
        floors = {leg: coverage_floor.fresh(figure) for leg, figure in legs.items()}
        (here / ".coverage-floor").write_text(coverage_floor.render(floors, "x"))

        def answer(call: Call) -> Answer:
            if call.program == "git":
                return git_lists.holds(call, tracked=not untracked)
            if call.program == "go":
                return Answer(
                    listed,
                    "".join(f"{here}/p{i}\n" for i in range(len(packages))).encode(),
                )
            one = packages[int(str(call.cwd).removeprefix(f"{here}/p"))]
            return Answer(
                one.status,
                f"Condition coverage: {one.taken}/{one.conditions}\n".encode(),
            )

        patched.setattr(
            go_toolchain,
            "toolchain",
            lambda _: go_toolchain.Toolchain("go", "gobco", {}),
        )
        with answering(answer) as tools:
            status = launcher.ended(lambda: cg.main([]))
    started = [call.cwd for call in tools.calls if call.program == "gobco"]
    if untracked or measured is None:
        assert (status, set(tools.programs())) == (0, {"git"})
        assert ", skipped" in tools.out
        return
    failed = next((i for i, one in enumerate(packages) if one.status), None)
    if listed:
        assert (status, started) == (1, [])
        assert f"go list exited {listed}" in tools.err
        return
    last = len(packages) if failed is None else failed + 1
    assert started == [f"{here}/p{i}" for i in range(last)]
    total = sum(one.conditions for one in packages)
    if failed is not None:
        assert status == 1
        assert f"gobco failed in p{failed} " in tools.err
        return
    if not total:
        assert status == 1
        assert "gobco counted no conditions" in tools.err
        return
    # The figure is printed to 16 digits, so the floor is held to those.
    figure = Decimal(f"{sum(one.taken for one in packages) * 100 / total:.16g}")
    assert status == int(figure < floors[cg.LEG].floor)
    assert ("holds its floor" in tools.out) == (status == 0)
