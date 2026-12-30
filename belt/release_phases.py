"""lint:release-phases: the release graph's commitment barrier (#349).

The task's file has the reasons and the nine
rules; this is its logic (#2191). Each orchestrator named is read
through belt/workflow_yaml.py, yq: its jobs as the document holds them,
and each job's `# phase:` marker where it stands (#3493). A marker is
the line directly above a job id, at the id's own column; one anywhere
else in the file is a stray, itself a defect.

The orchestrators are the tracked publish.yml and continuous.yml, read
in git's order; with neither tracked the command skips (#2706). An
orchestrator is a workflow that declares `workflow_call`: a
repository's caller stub of the same name declares none and is not
judged (#858), and when none is one the command skips the same way.
Each is judged on its own, so one archetype's guard cannot satisfy the
other's (#717).

Usage:
  belt release-phases

Exit 0 with a line per orchestrator (or the skip line), 1 with one
refusal per broken orchestrator, 2 when a workflow cannot be read or
does not say what a job holds: each a `findings.RefusedError`, together
a group, for the launcher to write. Stdlib plus yq.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass

from belt import decoded, findings, tracked, workflow_command, workflow_yaml
from belt.skipped import skipped

EXIT_ERROR = 2
# The orchestrators, as the task names them; each is judged only where
# it declares workflow_call.
ORCHESTRATORS = (".github/workflows/publish.yml", ".github/workflows/continuous.yml")
PHASES = ("admit", "build", "prove", "commit-point", "publish", "attest", "record")
PRE_BARRIER = ("admit", "build", "prove")
MARKER = "phase: "
COMMIT_POINT = "commit-point"
TESTS_COMMIT_POINT = re.compile(r"needs\.commit-point\.result == .success.")
TAGGER = "$/.github/workflows/tag-images.yml"
SIGNER = "monumental-archive/signer/.github/workflows/sign.yml@"
LEVEL = "level"
REMEDY = [
    "every publish/attest job must reach commit-point (#349 finding 1);",
    "see the PHASES header in the orchestrator named above",
]


@dataclass(frozen=True)
class Job:
    """One job, as the barrier's rules read it."""

    name: str
    phase: str
    needs: list[str]
    tags: bool
    signs: bool
    tests_commit_point: bool
    id_token: bool
    contents_write: bool


@dataclass(frozen=True)
class Graph:
    """One orchestrator's jobs in file order, and its misplaced markers."""

    jobs: list[Job]
    missing: list[str]
    strays: list[str]


def markers(name: str) -> tuple[dict[str, str], list[str]]:
    """Read a workflow's phase markers by where they stand.

    Returns:
        Job id to all that the marker directly above it says after
        `phase: `; and what each marker that stands anywhere else says,
        in file order.

    """
    above = {
        (node.line - 1, node.column): node.path.removeprefix("jobs/")
        for node in workflow_yaml.nodes(name)
        if node.key and re.fullmatch(r"jobs/[^/]+", node.path)
    }
    phases: dict[str, str] = {}
    strays: list[str] = []
    for remark in workflow_yaml.remarks(name):
        if not remark.text.startswith(MARKER):
            continue
        phase = remark.text.removeprefix(MARKER)
        job = above.get((remark.line, remark.column)) if remark.whole else None
        if job is None:
            strays.append(phase)
        else:
            phases[job] = phase
    return phases, strays


def needs_of(job: dict[str, object], where: str) -> list[str]:
    """Read a job's `needs`, one id or a list of them.

    Returns:
        The ids it needs, in the order written; none when absent.

    """
    value = job.get("needs")
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    found = decoded.as_array(value, where)
    return [decoded.as_str(v, f"{where}[{i}]") for i, v in enumerate(found)]


def calls(job: dict[str, object], workflow: str) -> bool:
    """Say whether a job's `uses` calls a workflow.

    Returns:
        True when `uses` is a string that starts with `workflow`.

    """
    uses = job.get("uses")
    return isinstance(uses, str) and uses.startswith(workflow)


def tests_commit_point(job: dict[str, object]) -> bool:
    """Say whether a job's `if` tests commit-point's result.

    Returns:
        True when `if` is a string that tests it for success.

    """
    condition = job.get("if")
    return (
        isinstance(condition, str) and TESTS_COMMIT_POINT.search(condition) is not None
    )


def graph(
    document: dict[str, object], phases: dict[str, str], strays: list[str]
) -> Graph:
    """Read one orchestrator's jobs, with the markers `markers` read.

    A job whose grants neither it nor the workflow states is
    `workflow_yaml.held`'s refusal.

    Returns:
        The graph the rules judge.

    """
    jobs: list[Job] = []
    held = workflow_yaml.held(document)
    for name, job in workflow_yaml.jobs(document).items():
        jobs.append(
            Job(
                name=name,
                phase=phases.get(name, ""),
                needs=needs_of(job, f"jobs.{name}.needs"),
                tags=calls(job, TAGGER),
                signs=calls(job, SIGNER),
                tests_commit_point=tests_commit_point(job),
                id_token=held[name].get("id-token") == "write",
                contents_write=held[name].get("contents") == "write",
            )
        )
    missing = [job.name for job in jobs if job.name not in phases]
    return Graph(jobs=jobs, missing=missing, strays=strays)


def reached(start: str, needs: dict[str, list[str]]) -> set[str]:
    """Name every job one job reaches through transitive needs.

    Returns:
        The ids on some chain of needs from it, itself not among them.

    """
    seen: set[str] = set()
    frontier = {start}
    while frontier:
        frontier = {edge for job in frontier for edge in needs.get(job, ())} - seen
        seen |= frontier
    return seen


def barrier(found: Graph) -> list[str]:
    """Judge the barrier: rules 1 to 3 of the task's comment.

    Returns:
        Each problem, in the order the rules run.

    """
    bad = []
    point: str | None = None
    for job in found.jobs:
        if job.phase not in PHASES:
            bad.append(f'{job.name}: unknown phase "{job.phase}"')
        if job.phase == COMMIT_POINT:
            if point is not None:
                bad.append(f"{job.name}: second commit-point ({point} already is)")
            point = job.name
    if found.missing:
        bad.append("jobs with no # phase: marker: " + " ".join(found.missing))
    if found.strays:
        bad.append("markers not directly above a job id: " + " ".join(found.strays))
    if point is None:
        return [*bad, "no commit-point job"]
    if point != COMMIT_POINT:
        bad.append(f"the commit-point job must be named commit-point, got {point}")
    want = ["guard", *(j.name for j in found.jobs if j.phase == "prove")]
    have = next(j.needs for j in found.jobs if j.name == point)
    bad += [f"commit-point needs is missing {w}" for w in want if w not in have]
    bad += [
        f"commit-point needs {g}, which is neither guard nor a prove job"
        for g in have
        if g not in want
    ]
    return bad


def tag_order(job: Job, found: Graph) -> list[str]:
    """Judge one tag job against rule 8 (#1280).

    Returns:
        Its problem, or none.

    """
    if not job.tags:
        return []
    if any(j.name == "attach" for j in found.jobs):
        if "attach" in job.needs:
            return []
        late = (
            "without needing attach — a registry tag is the last thing a release does"
        )
        return [f"tag job {job.name} calls tag-images.yml {late} (#1280)"]
    signers = {j.name for j in found.jobs if j.signs}
    if signers.intersection(job.needs):
        return []
    unsigned = (
        "without needing a sign.yml job — with no attach, a tag names only signed bytes"
    )
    return [f"tag job {job.name} calls tag-images.yml {unsigned} (#1280)"]


def consequence(job: Job, found: Graph) -> list[str]:
    """Judge one job against rules 4 to 8.

    Returns:
        Its problems, in the order the rules run.

    """
    bad = []
    needs = {j.name: j.needs for j in found.jobs}
    if job.phase == "publish":
        if COMMIT_POINT not in job.needs:
            bad.append(f"publish job {job.name} does not need commit-point directly")
        if not job.tests_commit_point:
            bad.append(f"publish job {job.name} never tests needs.commit-point.result")
    if job.phase in {"publish", "attest"} and COMMIT_POINT not in reached(
        job.name, needs
    ):
        bad.append(
            f"{job.phase} job {job.name} cannot reach commit-point through needs"
        )
    if job.phase in PRE_BARRIER and (job.id_token or job.contents_write):
        bad.append(
            f"{job.phase} job {job.name} holds id-token or contents write"
            " — pre-barrier jobs sign and publish nothing"
        )
    bad += tag_order(job, found)
    if job.phase == "record":
        if job.id_token:
            bad.append(
                f"record job {job.name} holds id-token"
                " — a record writes down what happened, it signs nothing"
            )
        bad += [
            f"{other.name} needs record job {job.name}"
            " — a record is terminal and cannot gate anything"
            for other in found.jobs
            if job.name in other.needs
        ]
    return bad


def rejudged(found: Graph) -> list[str]:
    """Judge the level job: rule 9 (#2397).

    Returns:
        Its problems: no such job, or each publish or attest job it
        does not reach through needs, in file order.

    """
    needs = {j.name: j.needs for j in found.jobs}
    if LEVEL not in needs:
        return [
            f"no {LEVEL} job — nothing re-judges the levels after this publish (#2397)"
        ]
    behind = reached(LEVEL, needs)
    return [
        f"{LEVEL} cannot reach {job.phase} job {job.name} through needs"
        " — the levels would be re-judged before it finishes (#2397)"
        for job in found.jobs
        if job.phase in {"publish", "attest"}
        and job.name != LEVEL
        and job.name not in behind
    ]


def orchestrator(name: str) -> Graph | None:
    """Read one tracked workflow as an orchestrator.

    A workflow yq cannot read, or one not of a workflow's shape, is an
    UndecodableError.

    Returns:
        Its graph, or None when it declares no workflow_call.

    """
    document = workflow_yaml.document(name)
    if "workflow_call" not in workflow_yaml.events(document):
        return None
    return graph(document, *markers(name))


def problems(found: Graph) -> list[str]:
    """Judge one orchestrator against every rule.

    Returns:
        Each problem; none when the barrier is intact.

    """
    bad = barrier(found)
    for job in found.jobs:
        bad += consequence(job, found)
    return bad + rejudged(found)


def main(argv: list[str]) -> int:
    """Judge every tracked orchestrator.

    Returns:
        0 when every barrier is intact, or with the skip line when no
        orchestrator is tracked or none declares workflow_call.

    Raises:
        ExceptionGroup: a refusal per broken orchestrator, status 1, and
            one for a workflow that cannot be read, status EXIT_ERROR,
            which ends the judging.

    """
    argparse.ArgumentParser(
        prog="belt release-phases",
        description="Judge each release orchestrator's commitment barrier",
    ).parse_args(argv)
    intact: list[str] = []
    refused: list[findings.RefusedError] = []
    for name in tracked.tracked(*ORCHESTRATORS):
        try:
            found = orchestrator(name)
        except decoded.UndecodableError as err:
            refused.append(
                findings.RefusedError(str(err), subject=name, status=EXIT_ERROR)
            )
            break
        if found is None:
            continue
        bad = problems(found)
        if bad:
            refused.append(
                findings.RefusedError(
                    "the commitment barrier is unwired:",
                    [*bad, *REMEDY],
                    subject=name,
                )
            )
        else:
            intact.append(f"{name}: {len(found.jobs)} jobs, barrier intact")
    for line in intact:
        workflow_command.say(f"lint:release-phases: {line}")
    if refused:
        raise ExceptionGroup("lint:release-phases is red", refused)
    if not intact:
        return skipped("no workflow_call release orchestrator here")
    return 0
