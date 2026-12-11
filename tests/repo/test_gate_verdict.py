"""The required check's verdict step, every branch (#1386).

`ci.yml`'s "Every part of the gate passed" step is `ci / ci`, the one
context the org ruleset names, so it must be red unless every part of
the gate was green. It stays shell in the workflow (it only prints what
other jobs computed), so these rows lift its `run:` block out of the
YAML by step name and run it under bash. Reading it out of the YAML is
what keeps the test on the code that ships.

The step reads its jobs from one `RESULTS` value, one job per line as
`name=result`, with `=false` appended where a skip is not a failure
(#2727): each row hands it the lines the workflow writes, results
planted.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, TypedDict, Unpack

import pytest

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from tests.support import shared as support

WORKFLOW = repo_support.CANON / ".github/workflows/ci.yml"
STEP = "- name: Every part of the gate passed"


def step_script() -> str:
    """Lift the verdict step's `run: |` block out of the workflow.

    Returns:
        The block as bash, dedented to column zero.

    Raises:
        AssertionError: No single step of that name, no `run: |` under
            it, or an empty block. Loud, never a skip: a test that found
            nothing to run reads as a passing one.

    """
    lines = WORKFLOW.read_text().splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == STEP]
    if len(starts) != 1:
        raise AssertionError(
            f"expected one {STEP!r} in {WORKFLOW}, found {len(starts)}"
        )
    runs = [i for i in range(starts[0] + 1, len(lines)) if lines[i].strip() == "run: |"]
    if not runs:
        raise AssertionError(f"no 'run: |' under {STEP!r}")
    key = lines[runs[0]]
    key_indent = len(key) - len(key.lstrip())
    block: list[str] = []
    for line in lines[runs[0] + 1 :]:
        if line.strip() and len(line) - len(line.lstrip()) <= key_indent:
            break
        block.append(line)
    while block and not block[-1].strip():
        block.pop()
    if not block:
        raise AssertionError(f"empty run block under {STEP!r}")
    indent = len(block[0]) - len(block[0].lstrip())
    return "\n".join(line[indent:] for line in block) + "\n"


# Each row: the jobs' results, and the verdict printed.
class Verdict(TypedDict, total=False):
    """The jobs a row may plant past the three every row names."""

    majors: str
    coverage: str
    split: str
    triage: str
    due: str
    mutants: str
    adopted: str


def verdict(
    plan: str,
    gate: str,
    pgrx: str,
    *,
    env: support.Env,
    **options: Unpack[Verdict],
) -> subprocess.CompletedProcess[str]:
    """Run the lifted step on one set of job results, as `RESULTS` lines.

    Returns:
        The run.

    """
    majors = options.get("majors", "[16, 17]")
    coverage = options.get("coverage", "skipped")
    split = options.get("split", "false")
    triage = options.get("triage", "skipped")
    due = options.get("due", "false")
    # The Python mutation gate (#2698): due where the tree adopts it.
    mutants = options.get("mutants", "skipped")
    adopted = options.get("adopted", "false")
    results = "\n".join([
        f"plan={plan}",
        f"gate={gate}",
        f"pgrx legs={pgrx}",
        f"coverage={coverage}={split}",
        f"release triage={triage}={due}",
        f"python mutants={mutants}={adopted}",
    ])
    return subprocess.run(
        ["bash", "-c", step_script()],
        env=env(RESULTS=results, MAJORS=majors),
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_every_part_green(env: support.Env) -> None:
    """Plan, gate and every planned leg passed."""
    done = verdict("success", "success", "success", env=env)
    assert done.returncode == 0, done.stderr
    assert (
        done.stdout == "ci: plan, gate and every pgrx leg (\\[16\\,\\ 17\\]) passed\n"
    )


def test_no_legs_planned_and_none_ran(env: support.Env) -> None:
    """A tree with no extension skips the legs, and that is green."""
    done = verdict("success", "success", "skipped", majors="[]", env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "ci: plan, gate and every pgrx leg (\\[\\]) passed\n"


def test_planned_legs_that_were_skipped(env: support.Env) -> None:
    """A skipped required leg must not count as passing."""
    done = verdict("success", "success", "skipped", env=env)
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::pgrx legs were skipped although majors were planned\n"
        "  planned: \\[16\\,\\ 17\\]\n"
    )


def test_a_failed_plan(env: support.Env) -> None:
    """The plan's result is named."""
    done = verdict("failure", "skipped", "skipped", majors="", env=env)
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n  job plan: failure\n"
        "::error::a job the gate needs did not succeed\n  job gate: skipped\n"
        "::error::pgrx legs were skipped although majors were planned\n"
        "  planned: ''\n"
    )


def test_a_cancelled_gate(env: support.Env) -> None:
    """The gate's result is named."""
    done = verdict("success", "cancelled", "success", env=env)
    assert done.returncode == 1, done.stderr
    assert (
        done.stdout
        == "::error::a job the gate needs did not succeed\n  job gate: cancelled\n"
    )


def test_a_failed_leg(env: support.Env) -> None:
    """A leg's failure is named."""
    done = verdict("success", "success", "failure", env=env)
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n  job pgrx\\ legs: failure\n"
    )


def test_sharded_tests_judged(env: support.Env) -> None:
    """A split leg's coverage job passed: green (#2049, #2160)."""
    done = verdict(
        "success", "success", "success", coverage="success", split="true", env=env
    )
    assert done.returncode == 0, done.stderr


def test_sharded_tests_never_judged(env: support.Env) -> None:
    """A split leg whose coverage job was skipped is red, by name."""
    done = verdict("success", "success", "success", split="true", env=env)
    assert done.returncode == 1, done.stderr
    assert (
        done.stdout
        == "::error::a job the gate needs did not succeed\n  job coverage: skipped\n"
    )


def test_a_failed_coverage_job(env: support.Env) -> None:
    """The coverage job's failure is named."""
    done = verdict(
        "success", "success", "success", coverage="failure", split="true", env=env
    )
    assert done.returncode == 1, done.stderr
    assert (
        done.stdout
        == "::error::a job the gate needs did not succeed\n  job coverage: failure\n"
    )


# The release triage (#2727): due on a release commit in the merge
# queue, and only there; every row above plants it skipped, not due.
def test_a_release_triage_that_passed(env: support.Env) -> None:
    """A due triage that passed is green."""
    done = verdict(
        "success", "success", "success", triage="success", due="true", env=env
    )
    assert done.returncode == 0, done.stderr


def test_a_failed_release_triage(env: support.Env) -> None:
    """A due triage that failed is red, by name."""
    done = verdict(
        "success", "success", "success", triage="failure", due="true", env=env
    )
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n"
        "  job release\\ triage: failure\n"
    )


def test_a_release_triage_skipped_when_due(env: support.Env) -> None:
    """A due triage that was skipped is red, as planned pgrx legs are."""
    done = verdict("success", "success", "success", due="true", env=env)
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n"
        "  job release\\ triage: skipped\n"
    )


def test_a_release_triage_skipped_when_not_due(env: support.Env) -> None:
    """Every other commit, and every pull-request run, skips it: green."""
    done = verdict("success", "success", "success", triage="skipped", env=env)
    assert done.returncode == 0, done.stderr


# The Python mutation gate (#2698): due where the tree adopts Python
# mutation; every row above plants it skipped, not adopted.
def test_python_mutants_judged(env: support.Env) -> None:
    """An adopting tree's mutation gate that passed is green."""
    done = verdict(
        "success", "success", "success", mutants="success", adopted="true", env=env
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("result", ["failure", "skipped", "cancelled"])
def test_python_mutants_not_passed(result: str, env: support.Env) -> None:
    """Adopted and not green, a skip too: red, by name."""
    done = verdict(
        "success", "success", "success", mutants=result, adopted="true", env=env
    )
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n"
        f"  job python\\ mutants: {result}\n"
    )


def test_python_mutants_skipped_when_not_adopted(env: support.Env) -> None:
    """A tree that adopts no Python mutation skips the job: green."""
    done = verdict("success", "success", "success", mutants="skipped", env=env)
    assert done.returncode == 0, done.stderr
