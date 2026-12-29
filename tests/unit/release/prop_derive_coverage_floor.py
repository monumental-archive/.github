"""derive_coverage_floor.py's step, whatever the forge and the tools answer.

The properties of `test_derive_coverage_floor.py`'s fixed rows (#3651),
over the forge's three answers for each job's figures, the measurement
that stands in for them and the majors an extension has:

- V: the gate's figures are read exactly where each of the forge's
  answers holds; where any does not, the step says why and measures.
- V: an extension's figures are read at every major or measured at every
  major, and never some of each.
- V: the floor is written from the figures read or measured, the same
  file either way, and stated as the release's; no floor file states
  none, and nothing is asked.
- R: a measurement that fails, or that gives no figure that reads, is a
  refusal: the floor stays as it was and no file is stated.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import coverage_floor, coverage_measure, decoded, findings
from belt.release import coverage_figures as figures
from belt.release import derive_coverage_floor as floor
from tests.support import prop_gh
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_json import JSON
from tests.unit.release.test_coverage_figures import (
    artifact,
    listing,
    run_record,
    zipped,
)

if TYPE_CHECKING:
    from collections.abc import Callable

SHA = "977d99f0ee27ca9d8a3c9c4cf5911105c88241bf"
OTHER = "2980f36dba6e88b75ecd97536850263c140a4103"
RUN, ARTIFACT = 7, 9
FIGURE = st.integers(910, 1000).map(lambda tenths: f"{tenths / 10}")
ENV = {
    "GITHUB_REPOSITORY": "o/r",
    "GH_TOKEN": "t",
    "VERSION": "1.1.0",
    # From the directory the step runs in.
    "GITHUB_OUTPUT": "output",
}


class Forge(NamedTuple):
    """The forge's answers for one job's figures, in the order asked."""

    listing: prop_gh.Answer
    run: prop_gh.Answer
    archive: prop_gh.Answer
    # Whether each holds, and the figures are this commit's.
    good: bool


def came(out: bytes) -> prop_gh.Answer:
    """Answer a call that came.

    Returns:
        Its answer.

    """
    return prop_gh.Answer(0, out, b"")


def bytes_of(value: object) -> st.SearchStrategy[bytes]:
    """Draw a document as gh prints it.

    Returns:
        Its bytes.

    """
    return prop_gh.single(st.just(value))


def kept(leg: str, figure: str) -> st.SearchStrategy[Forge]:
    """Draw the forge's answers for figures it kept, one of them wrong or none.

    Returns:
        The answers.

    """
    name = figures.name(SHA, leg)
    line = f"{leg or 'python'} {figure}\n"

    def named(head: str) -> dict[str, object]:
        return artifact(SHA, head, ident=ARTIFACT, run=RUN) | {"name": name}

    good = Forge(came(b""), came(b""), came(zipped(line)), good=True)
    entries = bytes_of(listing(named(SHA)))
    record = bytes_of(run_record(SHA))
    whole = st.tuples(entries, record).map(
        lambda said: good._replace(listing=came(said[0]), run=came(said[1]))
    )
    # An answer of another shape, another commit's, or none.
    no_listing = prop_gh.failed(st.just(b"")) | prop_gh.served(
        st.one_of(
            bytes_of(listing()),
            bytes_of(listing(named(OTHER))),
            prop_gh.single(JSON),
            st.binary(max_size=8),
        )
    )
    no_run = prop_gh.failed(st.just(b"")) | prop_gh.served(
        st.one_of(
            bytes_of(run_record(OTHER)),
            bytes_of(run_record(SHA, event="pull_request")),
            bytes_of(run_record(SHA, status="in_progress", conclusion=None)),
            prop_gh.single(JSON),
        )
    )
    no_archive = prop_gh.failed(st.just(b"")) | prop_gh.served(
        st.sampled_from([
            zipped(None),
            zipped(""),
            zipped("not a leg"),
            zipped(b"\xff"),
            zipped(f"{line}go 95.0\n") if leg else b"",
            zipped(line)[:-9],
            b"",
        ])
    )
    return st.one_of(
        whole,
        whole,
        st.builds(
            lambda all_, wrong: all_._replace(listing=wrong, good=False),
            whole,
            no_listing,
        ),
        st.builds(
            lambda all_, wrong: all_._replace(run=wrong, good=False), whole, no_run
        ),
        st.builds(
            lambda all_, wrong: all_._replace(archive=wrong, good=False),
            whole,
            no_archive,
        ),
    )


def tools_of(
    forges: dict[str, Forge], measured: tuple[int, str]
) -> Callable[[Call], Answer]:
    """Stand in for git, gh and mise.

    Returns:
        What each answers.

    """
    asked: list[str] = []

    def answer(call: Call) -> Answer:
        if call.program == "git":
            return Answer(0, f"{SHA}\n".encode())
        if call.program == "mise":
            status, said = measured
            reports = Path(call.env["ORG_COVERAGE_REPORTS"])
            (reports / figures.FILE).write_text(said)
            return Answer(status)
        path = call.argv[2]
        if "name=" in path:
            name = path.partition("name=")[2].partition("&")[0]
            leg = name.removeprefix("coverage-figures-").removesuffix(SHA).rstrip("-")
            asked.append(leg)
            said_ = forges[leg].listing
        elif path.endswith("/zip"):
            said_ = forges[asked[-1]].archive
        else:
            said_ = forges[asked[-1]].run
        return Answer(said_.status, said_.out, said_.err)

    return answer


class World(NamedTuple):
    """What the step meets: the forge's answers, the measurements, the tree."""

    forges: dict[str, Forge]
    # The gate's own check: its status, and the figures it leaves.
    measured: tuple[int, str]
    majors: list[str]
    # The extension's figures, where it is measured.
    extension: str
    # The figures the floor was adopted from; None where there is no floor.
    adopted: str | None


class Step(NamedTuple):
    """How the step ended, and what it left."""

    status: int | None
    floor: str | None
    output: str | None
    programs: list[str]
    err: str


def step(world: World, env: dict[str, str]) -> Step:
    """Run the step in a directory holding an adopted floor, or none.

    Returns:
        How it ended.

    """

    def lines(_label: str, selector: str) -> list[str]:
        if selector == "pgrx-majors":
            return world.majors
        return decoded.lines(world.extension)

    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
        answering(tools_of(world.forges, world.measured), **env) as tools,
    ):
        patched.chdir(tmp)
        patched.setattr(coverage_measure, "lines", lines)
        path, output = coverage_floor.DEFAULT_PATH, Path("output")
        if world.adopted is not None:
            path.touch()
            coverage_floor.adopt(path, world.adopted, "v1.0.0")
        got = outcome(lambda: floor.main([]))
        return Step(
            None if isinstance(got, findings.RefusedError) else got,
            path.read_text() if path.exists() else None,
            output.read_text() if output.exists() else None,
            tools.programs(),
            tools.err,
        )


def job(leg: str) -> st.SearchStrategy[tuple[str, Forge]]:
    """Draw one job's figure, and what the forge answers of it.

    Returns:
        Both.

    """
    return FIGURE.flatmap(lambda figure: st.tuples(st.just(figure), kept(leg, figure)))


def jobs_of(
    majors: list[str],
) -> st.SearchStrategy[tuple[list[str], dict[str, tuple[str, Forge]]]]:
    """Draw every job's figures: the gate's, and one for each major.

    Returns:
        The majors, and each job's by its leg, "" the gate's.

    """
    legs = ["", *(f"pgrx-pg{major}" for major in majors)]
    return st.tuples(
        st.just(majors), st.fixed_dictionaries({leg: job(leg) for leg in legs})
    )


# V: read, or measured, and one floor either way.
@given(
    st.sampled_from([[], [], ["17"], ["17", "18"]]).flatmap(jobs_of),
    st.sampled_from([
        None,
        None,
        None,
        "GH_TOKEN",
        "GITHUB_REPOSITORY",
        "GITHUB_OUTPUT",
    ]),
)
def test_figures_are_read_whole_or_measured(
    drawn: tuple[list[str], dict[str, tuple[str, Forge]]], unset: str | None
) -> None:
    """The floor of the figures, whichever way each came."""
    majors, jobs = drawn
    forges = {leg: forge for leg, (_, forge) in jobs.items()}
    legs = [f"pgrx-pg{major}" for major in majors]
    adopted = "python 90.0\n" + "".join(f"{leg} 90.0\n" for leg in legs)
    env = {name: value for name, value in ENV.items() if name != unset}
    # What is measured differs from what is read, so the floor tells them apart.
    remeasured = "".join(f"{leg} 99.9\n" for leg in legs)
    world = World(forges, (0, "python 99.8\n"), majors, remeasured, adopted)
    got = step(world, env)
    readable = unset not in {"GH_TOKEN", "GITHUB_REPOSITORY"}
    gate = readable and forges[""].good
    every = readable and all(forges[leg].good for leg in legs)
    source = f"python {jobs[''][0] if gate else 99.8}\n"
    if every:
        source += "".join(f"{leg} {jobs[leg][0]}\n" for leg in legs)
    else:
        source += remeasured
    stated = None if unset == "GITHUB_OUTPUT" else "files=.coverage-floor\n"
    assert (got.status, got.output) == (0, stated)
    assert ("mise" in got.programs) == (not gate)
    assert ("measuring every major" in got.err) == (bool(majors) and not every)
    refused = sum(not (readable and forge.good) for forge in forges.values())
    assert got.err.count("not reading the gate's figures: ") == refused
    assert got.floor == written(adopted, source)


def written(adopted: str, source: str | None = None) -> str:
    """Write an adopted floor, then what the ratchet gives for figures over it.

    Returns:
        The file.

    """
    with tempfile.TemporaryDirectory() as tmp, answering(lambda _call: Answer()):
        path = Path(tmp) / "floor"
        path.touch()
        coverage_floor.adopt(path, adopted, "v1.0.0")
        if source is not None:
            coverage_floor.adopt(path, source, "v1.1.0")
        return path.read_text()


NONE_KEPT = Forge(came(b"{}"), came(b""), came(b""), good=False)


# R: a measurement that is not one writes nothing.
@given(
    st.sampled_from([0, 0, 1, 137]),
    st.sampled_from(["python 95.0\n", "python 10.0\n", "", "python", "python x\n"])
    | st.text(st.characters(codec="utf-8"), max_size=8),
    st.sampled_from(["python 90.0\n", None]),
)
@example(0, "python 95.0\n", None)
def test_a_measurement_is_a_floor_or_a_refusal(
    status: int, said: str, adopted: str | None
) -> None:
    """The one that holds the ratchet's law is written; no other is."""
    got = step(World({"": NONE_KEPT}, (status, said), [], "", adopted), ENV)
    if adopted is None:
        assert (got.status, got.floor, got.output, got.programs) == (
            0,
            None,
            "files=\n",
            [],
        )
        return
    # The commit is named, the forge has none, and the gate's own check runs.
    assert got.programs == ["git", "gh", "mise"]
    before = written(adopted)
    if got.status is None:
        assert (got.floor, got.output) == (before, None)
        return
    assert status == 0
    assert got.output == "files=.coverage-floor\n"
    assert got.floor == written(adopted, said)
