"""release_phases.py, the commitment barrier, on orchestrators nobody wrote.

The properties of `test_release_phases.py`'s fixed rows (#3655), over
generated workflows:

- V: a marker is a job's exactly when it is the line of comment directly
  above the job's id, at its column; every other is a stray, in file order.
- T: a job's `needs` reads as the ids written, one or a list, and its `if`
  is a test of commit-point only where it is written as one.
- V: a graph the rules accept is one with every edge they ask for, and each
  one taken away is a problem that names the job.
- V: each orchestrator is judged by itself, in git's order, one that is no
  reusable workflow is passed over, and one that cannot be read ends the
  judging.
- R: an orchestrator of any shape is judged or refused by its name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import dataclasses
import json
from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, release_phases
from tests.support import prop_workflows as drawn
from tests.support import release_phases as fixtures
from tests.support import trees
from tests.support.ended import ended
from tests.support.lost_comments import refusal
from tests.support.prop_damaged import broken
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support.prop_workflows import Workflow

TASK = "lint:release-phases"
MARKERS = st.sampled_from([
    *(f"phase: {phase}" for phase in release_phases.PHASES),
    "phase: x y",
    "phase:",
    "a phase: build",
])


@given(drawn.workflows(comments=MARKERS))
def test_a_marker_is_the_job_ids_below_it(workflow: Workflow) -> None:
    """The line above, at the column; every other marker is a stray."""
    jobs = {
        (node.line, node.column): node.path.partition("/")[2]
        for node in workflow.nodes
        if node.key and node.path.startswith("jobs/") and node.path.count("/") == 1
    }
    phases: dict[str, str] = {}
    strays: list[str] = []
    for remark in workflow.remarks:
        word, _, phase = remark.text.partition(": ")
        if word != "phase" or not phase:
            continue
        job = jobs.get((remark.line + 1, remark.column))
        if job is None or not remark.whole:
            strays.append(phase)
        else:
            phases[job] = phase
    with workflow.planted() as path:
        why = refusal(workflow)
        if not why:
            assert release_phases.markers(str(path)) == (phases, strays)
            return
        with pytest.raises(decoded.UndecodableError) as refused:
            release_phases.markers(str(path))
    assert str(refused.value) == why


@given(drawn.NEEDS | JSON)
def test_needs_reads_as_the_ids_written(needs: object) -> None:
    """One, a list, or none; anything else is refused by its place."""
    job = {"needs": needs}
    if isinstance(needs, str):
        assert release_phases.needs_of(job, "jobs.a.needs") == [needs]
    elif needs is None:
        assert release_phases.needs_of(job, "jobs.a.needs") == []
    elif decoded.is_strings(needs):
        assert release_phases.needs_of(job, "jobs.a.needs") == needs
    else:
        with pytest.raises(decoded.UndecodableError) as refused:
            release_phases.needs_of(job, "jobs.a.needs")
        assert str(refused.value).startswith("jobs.a.needs")


RESULT = "needs.commit-point.result"
CONDITIONS = {
    f"{RESULT} == 'success'": True,
    f"always() && {RESULT} == 'success' && x": True,
    f"${{{{ {RESULT} == 'success' }}}}": True,
    f"{RESULT} != 'success'": False,
    f"{RESULT} == 'failure'": False,
    "needs.commit-points.result == 'success'": False,
    "success()": False,
}


@given(st.sampled_from(list(CONDITIONS)) | JSON)
def test_an_if_that_tests_commit_point_is_one(condition: object) -> None:
    """Said of the string alone, whatever else the condition holds."""
    tests = isinstance(condition, str) and CONDITIONS.get(condition, False)
    assert release_phases.tests_commit_point({"if": condition}) == tests


def job(name: str, phase: str, *needs: str, tags: bool = False) -> release_phases.Job:
    """Build a job the rules accept, given its needs.

    Returns:
        The job.

    """
    return release_phases.Job(
        name=name,
        phase=phase,
        needs=list(needs),
        tags=tags,
        signs=phase == "attest",
        tests_commit_point=phase == "publish",
        id_token=phase == "attest",
        contents_write=phase in {"publish", "attest"},
    )


def draw_graph(draw: st.DrawFn) -> list[release_phases.Job]:
    """Draw a graph the rules accept, its jobs in any order.

    Returns:
        Its jobs.

    """
    count = st.integers(0, 2)
    proves = [f"prove-{i}" for i in range(draw(count))]
    ships = [f"ship-{i}" for i in range(draw(count))]
    signs = [f"sign-{i}" for i in range(1, 1 + draw(count))]
    # With an attach a tag waits for it; with none, for what is signed.
    before = draw(st.sampled_from(["attach", "sign-0"]))
    jobs = [
        job("guard", "admit"),
        *(job(name, "prove", "guard") for name in proves),
        job("commit-point", "commit-point", "guard", *proves),
        *(job(name, "publish", "commit-point") for name in ships),
        *(job(name, "attest", "commit-point", *ships) for name in signs),
        job(before, "attest", "commit-point"),
        job("tag", "publish", "commit-point", before, tags=True),
        job("level", "publish", "commit-point", *ships, *signs, "tag"),
        job("record", "record", "level"),
    ]
    return draw(st.permutations(jobs))


@given(st.composite(draw_graph)(), st.data())
def test_each_edge_the_barrier_asks_for_is_held(
    jobs: list[release_phases.Job], data: st.DataObject
) -> None:
    """Accepted whole; an edge gone, or a grant before the barrier, is named."""
    whole = release_phases.Graph(jobs=jobs, missing=[], strays=[])
    assert release_phases.problems(whole) == []
    edges = [
        (each.name, need)
        for each in jobs
        if each.name in {"commit-point", "tag"} or each.name.startswith("ship")
        for need in each.needs
    ]
    name, need = data.draw(st.sampled_from(edges))
    cut = [
        dataclasses.replace(each, needs=[one for one in each.needs if one != need])
        if each.name == name
        else each
        for each in jobs
    ]
    found = release_phases.problems(dataclasses.replace(whole, jobs=cut))
    assert any(name in problem for problem in found), found
    early = [
        dataclasses.replace(each, id_token=True) if each.name == "guard" else each
        for each in jobs
    ]
    (held,) = release_phases.problems(dataclasses.replace(whole, jobs=early))
    assert held.startswith("admit job guard holds id-token or contents write")


# One thing changed in a graph the rules accept, and what they say of it:
# the job it is done to, the change, and the words of the problem.
BROKEN: dict[
    str, tuple[str, Callable[[release_phases.Job], release_phases.Job], str]
] = {
    "a phase": (
        "guard",
        lambda job: dataclasses.replace(job, phase="x"),
        'guard: unknown phase "x"',
    ),
    "a second point": (
        "tag",
        lambda job: dataclasses.replace(job, phase="commit-point"),
        "second commit-point (",
    ),
    "an untested point": (
        "tag",
        lambda job: dataclasses.replace(job, tests_commit_point=False),
        "tag never tests",
    ),
    "a grant early": (
        "guard",
        lambda job: dataclasses.replace(job, contents_write=True),
        "admit job guard holds",
    ),
    "a record's grant": (
        "record",
        lambda job: dataclasses.replace(job, id_token=True),
        "record holds id-token",
    ),
    "a tag of nothing signed": (
        "tag",
        lambda job: dataclasses.replace(job, needs=["commit-point"]),
        "tag job tag",
    ),
    "a record waited for": (
        "guard",
        lambda job: dataclasses.replace(job, needs=["record"]),
        "guard needs record job",
    ),
}


@given(st.composite(draw_graph)(), st.sampled_from(list(BROKEN)))
def test_one_thing_wrong_is_named(jobs: list[release_phases.Job], what: str) -> None:
    """Whatever the order of the jobs, and however many there are."""
    name, change, why = BROKEN[what]
    changed = [change(each) if each.name == name else each for each in jobs]
    found = release_phases.Graph(jobs=changed, missing=[], strays=[])
    assert any(why in problem for problem in release_phases.problems(found))


@given(
    st.composite(draw_graph)(),
    st.lists(st.sampled_from(["build", "x"])),
    st.lists(st.sampled_from(["guard", "level"]), unique=True),
)
def test_a_marker_out_of_place_is_named(
    jobs: list[release_phases.Job], strays: list[str], missing: list[str]
) -> None:
    """Each stray, and each job with none; a point of another name too."""
    graph = release_phases.Graph(jobs=jobs, missing=missing, strays=strays)
    want = [f"jobs with no # phase: marker: {' '.join(missing)}"] if missing else []
    if strays:
        want.append(f"markers not directly above a job id: {' '.join(strays)}")
    assert release_phases.problems(graph) == want
    named = [
        dataclasses.replace(
            each,
            name=each.name.replace("commit-point", "point"),
            needs=[need.replace("commit-point", "point") for need in each.needs],
        )
        for each in jobs
    ]
    found = release_phases.barrier(dataclasses.replace(graph, jobs=named))
    assert found == [
        *want,
        "the commit-point job must be named commit-point, got point",
    ]


# What an orchestrator can be, and its file.
STATES = {
    "intact": fixtures.GOOD,
    "stub": fixtures.GOOD.replace("workflow_call:", "push:"),
    "unmarked": fixtures.GOOD.replace("  # phase: admit\n", ""),
    "unread": "on: [push\n",
}


@given(
    st.dictionaries(
        st.sampled_from([fixtures.CONTINUOUS, fixtures.PUBLISH]),
        st.sampled_from(list(STATES)),
    )
)
def test_each_orchestrator_is_judged_by_itself(states: dict[str, str]) -> None:
    """What holds is said, then each that does not, until one is not read."""
    with trees.standing({name: STATES[state] for name, state in states.items()}):
        said = ended(TASK, lambda: release_phases.main([]))
    order = [(name, states[name]) for name in sorted(states)]
    read = [state for _, state in order]
    if "unread" in read:
        order = order[: read.index("unread") + 1]
    intact = [name for name, state in order if state == "intact"]
    red = [name for name, state in order if state in {"unmarked", "unread"}]
    out = "".join(f"{TASK}: {name}: 7 jobs, barrier intact\n" for name in intact)
    if not intact and not red:
        out = f"{TASK}: no workflow_call release orchestrator here, skipped\n"
    assert said.out == out
    named = [each.partition(": ")[0] for each in said.err.split(f"{TASK}: ")[1:]]
    assert named == red
    assert said.status == (2 if "unread" in read else int(bool(red)))


@given(drawn.DOCUMENT.flatmap(broken))
def test_any_shape_is_judged_or_refused(shape: object) -> None:
    """Never a traceback, and what is said of the file names it."""
    with trees.standing({fixtures.PUBLISH: json.dumps(shape)}):
        said = ended(TASK, lambda: release_phases.main([]))
    assert said.status == 0 or fixtures.PUBLISH in said.err
