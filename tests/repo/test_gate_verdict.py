"""The required check's verdict step, every branch (#1386).

`ci.yml`'s "Every part of the gate passed" step is `ci / ci`, the one
context the org ruleset names, so it must be red unless every part of
the gate was green. It stays shell in the workflow (it only prints what
other jobs computed), so these rows lift its `run:` block out of the
YAML by step name and run it under bash. Reading it out of the YAML is
what keeps the test on the code that ships.

The step before it names the mutation jobs GATE_MUTANTS skipped
(#2977), and its rows lift it the same way; when a mutation job runs is
its own `if:`, read out of ci.yml and answered here for each event.

The step reads its jobs from one `RESULTS` value, one job per line as
`name=result`, with `=false` appended where a skip is not a failure
(#2727): each row hands it the lines the workflow writes, results
planted.
"""

from __future__ import annotations

import re
import subprocess
from typing import TYPE_CHECKING, TypedDict, Unpack

import pytest

from belt import decoded, typed_std, workflow_yaml
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

WORKFLOW = repo_support.CANON / ".github/workflows/ci.yml"
STEP = "- name: Every part of the gate passed"
# The languages whose mutation the gate judges (#2977), as the job names
# spell them.
LANGUAGES = ("rust", "go", "python", "typescript")
SWITCHED = "- name: Name the mutation jobs the switch skipped"
# TypeScript's one verdict over its runners (#2996) and the one listing
# before them (#3115): each its job, and its line in the results. Rust's,
# Go's and Python's runners wait for a listing too, whatever their number
# (#3175, #3176, #3829).
WAITING = ("rust", "go", "python")
LISTED = (*WAITING, "typescript")
# The languages whose runners judge nothing, and one job does after them.
JUDGED = ("go", "typescript")
VERDICT = "typescript-mutants-verdict"
LISTING = "typescript-mutants-listing"
LISTING_LINE = "typescript mutants listing"
# One language of that step's list, and its expression.
ENTRY = re.compile(r"(?P<name>\w+)=\$\{\{ (?P<asked>.*?) \}\}")


def step_script(step: str = STEP) -> str:
    """Lift a step's `run: |` block out of the workflow.

    Returns:
        The block as bash, dedented to column zero.

    Raises:
        AssertionError: No single step of that name, no `run: |` under
            it, or an empty block. Loud, never a skip: a test that found
            nothing to run reads as a passing one.

    """
    lines = WORKFLOW.read_text().splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == step]
    if len(starts) != 1:
        raise AssertionError(
            f"expected one {step!r} in {WORKFLOW}, found {len(starts)}"
        )
    runs = [i for i in range(starts[0] + 1, len(lines)) if lines[i].strip() == "run: |"]
    if not runs:
        raise AssertionError(f"no 'run: |' under {step!r}")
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
        raise AssertionError(f"empty run block under {step!r}")
    indent = len(block[0]) - len(block[0].lstrip())
    return "\n".join(line[indent:] for line in block) + "\n"


# Each row: the jobs' results, and the verdict printed.
class Verdict(TypedDict, total=False):
    """The jobs a row may plant past the three every row names."""

    controls: tuple[str, str]
    planned: str
    coverage: str
    split: str
    triage: str
    due: str
    mutants: dict[str, tuple[str, str]]
    listed: dict[str, tuple[str, str]]
    judged: dict[str, tuple[str, str]]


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
    # Whether the caller pins a Postgres, so whether its legs are due.
    planned = options.get("planned", "true")
    controls, judging = options.get("controls", ("success", "true"))
    coverage = options.get("coverage", "skipped")
    split = options.get("split", "false")
    triage = options.get("triage", "skipped")
    due = options.get("due", "false")
    # Each language's mutation gate (#2977), its result and whether it is
    # due: its job's own `if:`.
    mutants = dict.fromkeys(LANGUAGES, ("skipped", "false")) | options.get(
        "mutants", {}
    )
    # The listings (#3115, #3175) and the verdicts over the runners of Go
    # (#3237) and TypeScript (#2996), the same way.
    listed = dict.fromkeys(LISTED, ("skipped", "false")) | options.get("listed", {})
    judged = dict.fromkeys(JUDGED, ("skipped", "false")) | options.get("judged", {})
    results = "\n".join([
        f"plan={plan}",
        f"source controls={controls}={judging}",
        f"gate={gate}",
        f"pgrx legs={pgrx}={planned}",
        f"coverage={coverage}={split}",
        f"release triage={triage}={due}",
        *(f"{name} mutants={got}={due_}" for name, (got, due_) in mutants.items()),
        *(
            f"{name} mutants listing={got}={due_}"
            for name, (got, due_) in listed.items()
        ),
        *(
            f"{name} mutants verdict={got}={due_}"
            for name, (got, due_) in judged.items()
        ),
    ])
    return subprocess.run(
        ["bash", "-c", step_script()],
        env=env(RESULTS=results),
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_every_part_green(env: support.Env) -> None:
    """Plan, gate and every planned leg passed."""
    done = verdict("success", "success", "success", env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "ci: every job the gate needs passed\n"


def test_no_legs_planned_and_none_ran(env: support.Env) -> None:
    """A tree with no extension skips the legs, and that is green."""
    done = verdict("success", "success", "skipped", planned="false", env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "ci: every job the gate needs passed\n"


def test_planned_legs_that_were_skipped(env: support.Env) -> None:
    """A skipped required leg must not count as passing."""
    done = verdict("success", "success", "skipped", env=env)
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n  job pgrx\\ legs: skipped\n"
    )


def test_a_failed_plan(env: support.Env) -> None:
    """The plan's result is named."""
    done = verdict("failure", "skipped", "skipped", env=env)
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n  job plan: failure\n"
        "::error::a job the gate needs did not succeed\n  job gate: skipped\n"
        "::error::a job the gate needs did not succeed\n  job pgrx\\ legs: skipped\n"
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


# The source controls (#3546): due on a pull request and in the merge
# queue; every row plants them passed.
@pytest.mark.parametrize("result", ["failure", "skipped", "cancelled"])
def test_source_controls_not_passed(result: str, env: support.Env) -> None:
    """Due and not green, a skip too: red, by name."""
    planted = (result, "true")
    done = verdict("success", "success", "success", controls=planted, env=env)
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n"
        f"  job source\\ controls: {result}\n"
    )


def test_source_controls_skipped_when_not_due(env: support.Env) -> None:
    """A push judges no change before it lands: the skip is green."""
    planted = ("skipped", "false")
    done = verdict("success", "success", "success", controls=planted, env=env)
    assert done.returncode == 0, done.stderr


def test_the_verdict_needs_the_source_controls() -> None:
    """`ci` needs the job, and passes its skip only off the two events."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    assert jobs["source-controls"]["name"] == "gate (source controls)"
    asked = asked_by("source-controls")
    assert asked == (
        "github.event_name == 'pull_request' || github.event_name == 'merge_group'"
    )
    assert required("source controls", "source-controls", asked)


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


# Each language's mutation gate (#2977): due on a pull request that
# touches a language the tree adopts, where GATE_MUTANTS is not off
# (#3059); every row above plants each skipped, not due.
@pytest.mark.parametrize("language", LANGUAGES)
def test_mutants_judged(language: str, env: support.Env) -> None:
    """A due mutation gate that passed is green."""
    planted = {language: ("success", "true")}
    done = verdict("success", "success", "success", mutants=planted, env=env)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("result", ["failure", "skipped", "cancelled"])
def test_mutants_not_passed(language: str, result: str, env: support.Env) -> None:
    """Due and not green, a skip too: red, by name."""
    planted = {language: (result, "true")}
    done = verdict("success", "success", "success", mutants=planted, env=env)
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n"
        f"  job {language}\\ mutants: {result}\n"
    )


def ci_step(marker: str) -> dict[str, object]:
    """Read one step of the `ci` job, by the line that names it.

    Returns:
        The step, as ci.yml writes it.

    """
    ci = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))["ci"]
    (step,) = [
        s for s in workflow_yaml.steps(ci) if f"- name: {s.get('name')}" == marker
    ]
    return step


def asked_by(job: str) -> str:
    """Read when a job runs, as ci.yml writes it.

    Returns:
        The expression, on one line.

    """
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    written = decoded.as_str(jobs[job]["if"], "if")
    return " ".join(written.removeprefix("${{").removesuffix("}}").split())


def condition(language: str) -> str:
    """Read when a language's mutation job runs, as ci.yml writes it.

    TypeScript's follows a job that may be skipped, so it opens with a
    status function (#3115); what it asks is the rest.

    Returns:
        The expression, on one line.

    """
    return asked_by(f"{language}-mutants").removeprefix("!cancelled() && ")


def unswitched(language: str) -> str:
    """Read what the switch's step asks of a language, as ci.yml writes it.

    Returns:
        The expression, on one line.

    """
    env = decoded.as_object(ci_step(SWITCHED)["env"], "env")
    text = " ".join(decoded.as_str(env["LANGUAGES"], "LANGUAGES").split())
    (asked,) = [
        typed_std.required(entry, "asked")
        for entry in ENTRY.finditer(text)
        if typed_std.required(entry, "name").lower() == language
    ]
    return asked


def compares(term: str, given: dict[str, str]) -> bool:
    """Answer one comparison, with a quoted string or, for `>`, a number.

    Returns:
        Whether it holds; GitHub reads a variable nobody set as empty,
        compares strings without case, and reads the empty one as 0.

    """
    name, operator, value = term.split()
    got = given.get(name, "").lower()
    if operator == ">":
        return int(got or "0") > int(value)
    return (got == value.strip("'")) is (operator == "==")


def holds(expression: str, given: dict[str, str]) -> bool:
    """Answer a chain of comparisons joined by `&&`.

    It may end in one group of such chains, `&& (... || ...)`.

    Returns:
        Whether every one holds, and one chain of the group.

    """
    chain, grouped, group = expression.partition(" && (")
    return all(compares(term, given) for term in chain.split(" && ")) and (
        not grouped
        or any(holds(one, given) for one in group.removesuffix(")").split(" || "))
    )


def due(
    expression: str,
    language: str,
    planned: tuple[str, str, str, str],
    listed: tuple[str, str] | None = None,
) -> bool:
    """Answer a mutation job's condition, or part of it, for one run.

    `planned` is the run's event, the plan's two answers (whether the
    tree adopts the language, and its runners) and GATE_MUTANTS; `listed`
    is the listing job's result and count, which the runners of LISTED
    ask: where none is given, what the listing's own condition makes of
    the run, with mutants to judge.

    Returns:
        Whether it holds.

    """
    if listed is None:
        ran = language in LISTED and due(
            asked_by(f"{language}-mutants-listing"), language, planned, ("", "")
        )
        listed = ("success", "36") if ran else ("skipped", "")
    name = f"needs.plan.outputs.{language}-mutants"
    listing = f"needs.{language}-mutants-listing"
    # The shared helper's name for it (#3175), and StrykerJS's own.
    counted = "mutants" if language == "typescript" else "count"
    named = (
        *("github.event_name", name, f"{name}-of", "vars.GATE_MUTANTS"),
        *(f"{listing}.result", f"{listing}.outputs.{counted}"),
    )
    return holds(expression, dict(zip(named, planned + listed, strict=True)))


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("switch", ["", "on"])
def test_a_planned_mutation_job_is_required(
    language: str, switch: str, env: support.Env
) -> None:
    """On a pull request with a count, the job runs, and a skip is red."""
    assert due(condition(language), language, ("pull_request", "true", "4", switch))
    planted = {language: ("skipped", "true")}
    done = verdict("success", "success", "success", mutants=planted, env=env)
    assert done.returncode == 1, done.stderr


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize(
    "planned",
    [
        ("merge_group", "true", "4", ""),
        ("push", "true", "4", ""),
        ("pull_request", "true", "0", ""),
        ("pull_request", "false", "0", ""),
        ("pull_request", "true", "4", "OFF"),
    ],
    ids=["merge-queue", "push", "untouched", "not-adopted", "switched-off"],
)
def test_a_mutation_job_with_no_work_is_skipped_green(
    language: str, planned: tuple[str, str, str, str], env: support.Env
) -> None:
    """The job's `if:` is false, and `ci` passes over its skip."""
    assert not due(condition(language), language, planned)
    planted = {language: ("skipped", "false")}
    done = verdict("success", "success", "success", mutants=planted, env=env)
    assert done.returncode == 0, done.stderr


def required(line: str, job: str, asked: str) -> bool:
    """Say whether `ci` needs a job, and passes its skip only where not due.

    Returns:
        Whether the verdict's list holds the job's line, its third field
        the condition given.

    """
    env = decoded.as_object(ci_step(STEP)["env"], "env")
    results = " ".join(decoded.as_str(env["RESULTS"], "RESULTS").split())
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    return (
        job in decoded.as_array(jobs["ci"]["needs"], "needs")
        and f"{line}=${{{{ needs.{job}.result }}}}=${{{{ {asked} }}}}" in results
    )


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_job_and_the_verdict_ask_the_same(language: str) -> None:
    """The verdict's third field is the job's own condition.

    So a skip passes exactly where the job was not due. The switch's
    step asks what the plan alone can say, without the switch: where it
    is off nothing was listed (#3115). For Rust, Go and Python that is what
    the listing asks, since the runners ask the listing alone (#3175, #3176,
    #3829).
    """
    asked = condition(language)
    assert required(f"{language} mutants", f"{language}-mutants", asked)
    first = asked_by(f"{language}-mutants-listing") if language in WAITING else asked
    planned, _, _ = first.partition(" && (")
    assert f"{unswitched(language)} && vars.GATE_MUTANTS != 'off'" == planned


# Go's and TypeScript's one verdict (#3237, #2996), a job of its own over
# every runner's result: a runner's red must not skip it, and it is due where
# they are.
@pytest.mark.parametrize("language", JUDGED)
@pytest.mark.parametrize("ran", ["success", "failure", "cancelled"])
def test_a_verdict_job_that_passed_after_its_runners(
    language: str, ran: str, env: support.Env
) -> None:
    """Green only where the runners are too: a clean verdict hides no red one."""
    done = verdict(
        "success",
        "success",
        "success",
        mutants={language: (ran, "true")},
        judged={language: ("success", "true")},
        env=env,
    )
    assert done.returncode == (0 if ran == "success" else 1), done.stderr


@pytest.mark.parametrize("language", JUDGED)
@pytest.mark.parametrize("result", ["failure", "skipped", "cancelled"])
def test_a_verdict_job_that_did_not_pass_is_red(
    language: str, result: str, env: support.Env
) -> None:
    """Due and not green, whatever its runners were: red, by name."""
    done = verdict(
        "success",
        "success",
        "success",
        mutants={language: ("success", "true")},
        judged={language: (result, "true")},
        env=env,
    )
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n"
        f"  job {language}\\ mutants\\ verdict: {result}\n"
    )


@pytest.mark.parametrize("language", JUDGED)
def test_the_verdict_job_is_required_and_due_as_its_runners_are(
    language: str,
) -> None:
    """`always()` and the runners' own condition, asked alike by `ci`.

    So it runs after a red or cancelled runner, and is skipped, with them
    and green, exactly where they were not due (the rows above hold that
    condition for each event and for the switch).
    """
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    runners = condition(language)
    job = f"{language}-mutants-verdict"
    assert asked_by(job) == f"always() && {runners}"
    waits = ["plan", f"{language}-mutants-listing", f"{language}-mutants"]
    assert jobs[job]["needs"] == waits
    assert required(f"{language} mutants verdict", job, runners)


# TypeScript's listing (#3115), one job before more than one runner.
def listed_run(
    of: str, listed: tuple[str, str], *, env: support.Env
) -> tuple[dict[str, bool], subprocess.CompletedProcess[str]]:
    """Judge a pull request's run: its count, and what the listing job made.

    Every job that ci.yml's own conditions start passes, but the listing,
    whose result is given; every other job is skipped.

    Returns:
        Whether the listing, the runners and the verdict are each due,
        and what `ci` said.

    """
    planned = ("pull_request", "true", of, "")
    asked = {
        "listing": asked_by(LISTING),
        "runners": condition("typescript"),
        "verdict": asked_by(VERDICT).removeprefix("always() && "),
    }
    dues = {
        job: due(expression, "typescript", planned, listed)
        for job, expression in asked.items()
    }

    def row(job: str) -> tuple[str, str]:
        return ("success", "true") if dues[job] else ("skipped", "false")

    done = verdict(
        "success",
        "success",
        "success",
        listed={"typescript": (listed[0], row("listing")[1])},
        mutants={"typescript": row("runners")},
        judged={"typescript": row("verdict")},
        env=env,
    )
    return dues, done


@pytest.mark.parametrize(
    ("of", "listed", "want"),
    [
        ("1", ("skipped", ""), (False, True, True)),
        ("2", ("success", "0"), (True, False, False)),
        ("2", ("success", "36"), (True, True, True)),
    ],
    ids=["one-runner", "no-mutant", "mutants"],
)
def test_the_runners_start_where_there_is_a_mutant_to_run(
    of: str,
    listed: tuple[str, str],
    want: tuple[bool, bool, bool],
    env: support.Env,
) -> None:
    """One runner lists for itself; several wait for a listing that is not 0."""
    dues, done = listed_run(of, listed, env=env)
    assert (dues["listing"], dues["runners"], dues["verdict"]) == want
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped"])
def test_a_listing_that_did_not_pass_is_red_and_starts_no_runner(
    result: str, env: support.Env
) -> None:
    """No runner, no verdict, and `ci` red for the listing by name."""
    dues, done = listed_run("2", (result, ""), env=env)
    assert dues == {"listing": True, "runners": False, "verdict": False}
    assert done.returncode == 1, done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n"
        f"  job typescript\\ mutants\\ listing: {result}\n"
    )


@pytest.mark.parametrize(
    "planned",
    [
        ("merge_group", "true", "4", ""),
        ("push", "true", "4", ""),
        ("pull_request", "true", "0", ""),
        ("pull_request", "false", "0", ""),
        ("pull_request", "", "", ""),
        ("pull_request", "true", "4", "OFF"),
    ],
    ids=["merge-queue", "push", "untouched", "not-adopted", "no-plan", "switched-off"],
)
def test_a_listing_with_no_runners_to_save_is_not_due(
    planned: tuple[str, str, str, str],
) -> None:
    """It is due only where the runners are."""
    assert not due(asked_by(LISTING), "typescript", planned)


def test_the_listing_job_is_required_and_the_runners_wait_for_it() -> None:
    """`ci` asks what the job does, and the runners' skip is not its skip.

    `!cancelled()` lets a runner start after a listing that was skipped,
    at a count of 1.
    """
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    assert required(LISTING_LINE, LISTING, asked_by(LISTING))
    assert jobs["typescript-mutants"]["needs"] == ["plan", LISTING]
    assert asked_by("typescript-mutants").startswith("!cancelled() && ")
    listing = workflow_yaml.steps(jobs[LISTING])[-1]
    assert jobs[LISTING]["outputs"] == {
        "mutants": f"${{{{ steps.{listing['id']}.outputs.mutants }}}}"
    }
    assert listing["run"] == ("mise run belt -- mutants-typescript listing")


def test_the_listing_job_installs_as_a_runner_does() -> None:
    """The same steps, the caller's dependencies included, up to the leg's own."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    listing = workflow_yaml.steps(jobs[LISTING])[:-1]
    assert listing == workflow_yaml.steps(jobs["typescript-mutants"])[: len(listing)]
    assert jobs[LISTING]["env"] == jobs["typescript-mutants"]["env"]


# Rust's, Go's and Python's listings (#3175, #3176, #3829), one job before
# any runner.
def listing_run(
    language: str, listed: tuple[str, str], *, env: support.Env
) -> tuple[bool, subprocess.CompletedProcess[str]]:
    """Judge a pull request that touches a language, by what its listing made.

    The listing is due, and the runners ci.yml's own condition starts pass.

    Returns:
        Whether the runners are due, and what `ci` said.

    """
    planned = ("pull_request", "true", "4", "")
    assert due(asked_by(f"{language}-mutants-listing"), language, planned)
    runners = due(condition(language), language, planned, listed)
    done = verdict(
        "success",
        "success",
        "success",
        listed={language: (listed[0], "true")},
        mutants={language: ("success", "true") if runners else ("skipped", "false")},
        env=env,
    )
    return runners, done


@pytest.mark.parametrize("language", WAITING)
@pytest.mark.parametrize(
    ("count", "started"), [("0", False), ("1", True), ("36", True)]
)
def test_runners_start_where_something_was_listed(
    language: str, count: str, *, started: bool, env: support.Env
) -> None:
    """A listing of 0 starts none, and `ci` is green either way."""
    runners, done = listing_run(language, ("success", count), env=env)
    assert (runners, done.returncode) == (started, 0), done.stdout


@pytest.mark.parametrize("language", WAITING)
@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped"])
def test_a_listing_that_did_not_pass_is_red_by_name(
    language: str, result: str, env: support.Env
) -> None:
    """No runner starts, and `ci` names the listing alone."""
    runners, done = listing_run(language, (result, ""), env=env)
    assert (runners, done.returncode) == (False, 1), done.stderr
    assert done.stdout == (
        "::error::a job the gate needs did not succeed\n"
        f"  job {language}\\ mutants\\ listing: {result}\n"
    )


# Go's and Python's runners read the plan's `test-slot` themselves.
@pytest.mark.parametrize(
    ("language", "needs", "named"),
    [
        ("rust", "rust-mutants-listing", "rust,pgrx"),
        ("go", ["plan", "go-mutants-listing"], "go"),
        ("python", ["plan", "python-mutants-listing"], "python"),
    ],
    ids=WAITING,
)
def test_the_runners_are_what_the_listing_names(
    language: str, needs: str | list[str], named: str
) -> None:
    """Its shards are the matrix, and its count is every runner's `n`."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    job = f"{language}-mutants-listing"
    listing, runners = jobs[job], jobs[f"{language}-mutants"]
    assert required(f"{language} mutants listing", job, asked_by(job))
    assert runners["needs"] == needs
    last = workflow_yaml.steps(listing)[-1]
    assert last["run"] == (
        f'mise run belt -- mutants-{language} listing "${{RUNNERS}}"'
    )
    plan = f"needs.plan.outputs.{language}-mutants-of"
    assert last["env"] == {"MISE_ENV": named, "RUNNERS": f"${{{{ {plan} }}}}"}
    assert listing["outputs"] == {
        name: f"${{{{ steps.{last['id']}.outputs.{name} }}}}"
        for name in ("count", "shards", "of")
    }
    said = f"needs.{job}.outputs"
    strategy = decoded.as_object(runners["strategy"], "strategy")
    assert strategy["matrix"] == {"shard": f"${{{{ fromJSON({said}.shards) }}}}"}
    (leg,) = [
        env
        for step in workflow_yaml.steps(runners)
        if "MUTANTS_SHARD" in (env := decoded.as_object(step.get("env", {}), "env"))
    ]
    assert leg["MUTANTS_SHARD"] == f"${{{{ matrix.shard }}}}/${{{{ {said}.of }}}}"


# What Rust's, Go's and Python's runners start from (#3370, #3460, #3310),
# made by the push: each its job, and its line in the results.
BUILD = "rust-mutants-build"
KEPT = "python-mutants-build"


@pytest.mark.parametrize(
    ("language", "line"),
    [
        ("rust", "rust mutation build"),
        ("go", "gomu build"),
        ("python", "python mutation build"),
    ],
)
def test_the_push_makes_the_build_and_ci_needs_it(language: str, line: str) -> None:
    """Due where the push may save a cache and the tree adopts, and only there.

    It asks nothing of the switch: the weekly run starts from it too.
    """
    env = decoded.as_object(workflow_yaml.document(WORKFLOW)["env"], "env")
    saving = " ".join(decoded.as_str(env["ORG_GATE_CACHE_SAVE"], "SAVE").split())
    saving = saving.removeprefix("${{ ").removesuffix(" }}")
    job = f"{language}-mutants-build"
    asked = asked_by(job)
    assert asked == f"{saving} && needs.plan.outputs.{language}-mutants != 'false'"
    assert required(line, job, asked)


def test_ci_needs_the_cache_prune() -> None:
    """Due on every push that may save an entry, and skipped green elsewhere (#3908)."""
    asked = asked_by("cache-prune").removeprefix("always() && ")
    env = decoded.as_object(workflow_yaml.document(WORKFLOW)["env"], "env")
    saving = " ".join(decoded.as_str(env["ORG_GATE_CACHE_SAVE"], "SAVE").split())
    assert saving == f"${{{{ {asked} }}}}"
    assert required("cache prune", "cache-prune", asked)


def without_the_token(steps: list[dict[str, object]]) -> list[dict[str, object]]:
    """Take the job's token from each install, as a job that saves does (#3951).

    Returns:
        The steps, each mise-action given no token.

    """
    return [
        step | {"with": decoded.as_object(step["with"], "with") | {"github_token": ""}}
        if "jdx/mise-action@" in decoded.as_str(step.get("uses", ""), "uses")
        else step
        for step in steps
    ]


def test_the_build_is_made_as_a_runner_makes_it() -> None:
    """The runners' steps and environment, less the install of cargo-mutants."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    runners = [
        step
        for step in workflow_yaml.steps(jobs["rust-mutants"])
        if step["name"] != "Install cargo-mutants, by name"
    ]
    # Less the restore of the build, the step after it, and the leg.
    shared = runners[:-3]
    assert shared[-1]["name"] == "Name the compiler the cargo caches hold"
    assert workflow_yaml.steps(jobs[BUILD])[: len(shared)] == without_the_token(shared)
    assert jobs[BUILD]["env"] == jobs["rust-mutants"]["env"]


def test_the_kept_mutants_are_made_as_a_runner_starts() -> None:
    """The runners' steps and environment, up to the restore of what this makes.

    And by the task they start, which names the tools their suite starts
    (#3894): the step names none of its own.
    """
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    *shared, _, leg = workflow_yaml.steps(jobs["python-mutants"])
    *first, make, save, _delete = workflow_yaml.steps(jobs[KEPT])
    assert first == without_the_token(shared)
    assert (make["run"], "env" in make) == (f"{leg['run']} build", False)
    assert save["name"] == "Save the kept mutants (default branch only)"
    assert jobs[KEPT]["env"] == jobs["python-mutants"]["env"]


@pytest.mark.parametrize(
    ("language", "job"),
    [
        ("go", "go-mutants"),
        ("go", "go-mutants-verdict"),
        ("python", "python-mutants"),
    ],
)
def test_a_listing_installs_as_the_jobs_after_it_do(language: str, job: str) -> None:
    """The same steps and the same environment, up to each job's own."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    listing = jobs[f"{language}-mutants-listing"]
    installs = workflow_yaml.steps(listing)[:-1]
    assert workflow_yaml.steps(jobs[job])[: len(installs)] == installs
    assert jobs[job]["env"] == listing["env"]


@pytest.mark.parametrize(
    ("language", "flat", "launched"),
    [
        ("go", None, "mise run belt -- mutants-go verdict --gate"),
        (
            "typescript",
            True,
            'python -I "${CANON_PATH:?}" mutants-typescript verdict',
        ),
    ],
    ids=JUDGED,
)
def test_the_verdict_job_reads_what_every_runner_kept(
    language: str, *, flat: bool | None, launched: str
) -> None:
    """The runners' artifacts, red or not, are what the verdict judges.

    Go's reports share one name, so each keeps its artifact's directory,
    and its verdict is over the caller's own Go, so it runs in the clone.
    """
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    kept = workflow_yaml.steps(jobs[f"{language}-mutants"])[-2:]
    ran = decoded.as_object(kept[0]["env"], "env")
    upload = decoded.as_object(kept[1]["with"], "with")
    assert ran["MUTANTS_SUMMARY_DIR"] == upload["path"]
    assert kept[1]["if"] == "${{ !cancelled() }}"
    assert upload["name"] == f"{language}-mutants-${{{{ matrix.shard }}}}"
    *_, gathered, judged = workflow_yaml.steps(jobs[f"{language}-mutants-verdict"])
    download = decoded.as_object(gathered["with"], "with")
    assert (download["pattern"], download.get("merge-multiple")) == (
        f"{language}-mutants-*",
        flat,
    )
    results = decoded.as_object(judged["env"], "env")["RESULTS"]
    assert results == download["path"]
    assert judged["run"] == f'{launched} "${{RESULTS}}"'


def skipped_by_the_switch(languages: str, summary: Path, *, env: support.Env) -> str:
    """Run the step that names what the switch skipped.

    Returns:
        What it wrote to the run's summary, which is what it printed.

    """
    summary.touch()
    done = subprocess.run(
        ["bash", "-c", step_script(SWITCHED)],
        env=env(LANGUAGES=languages, GITHUB_STEP_SUMMARY=str(summary)),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == summary.read_text()
    return done.stdout


def test_the_summary_names_each_language_switched_off(
    tmp_path: Path, env: support.Env
) -> None:
    """A language that was due is named; one that was not is not."""
    said = skipped_by_the_switch(
        "Rust=true\nGo=false\nTypeScript=true", tmp_path / "s", env=env
    )
    tail = (
        "mutation was skipped: GATE_MUTANTS is off."
        " The weekly run judges what this change touches.\n"
    )
    assert said == f"Rust {tail}TypeScript {tail}"


def blamed(
    language: str, planned: tuple[str, str, str], summary: Path, *, env: support.Env
) -> str:
    """Run the switch's step, off, on ci.yml's own answer for a language.

    Returns:
        What it said.

    """
    answer = due(unswitched(language), language, (*planned, "off"))
    line = f"{language}={str(answer).lower()}"
    return skipped_by_the_switch(line, summary, env=env)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_summary_names_a_language_the_switch_skipped(
    language: str, tmp_path: Path, env: support.Env
) -> None:
    """On a pull request with a count, only the switch kept the job from it."""
    said = blamed(language, ("pull_request", "true", "4"), tmp_path / "s", env=env)
    assert said.startswith(f"{language} mutation was skipped: GATE_MUTANTS is off.")


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize(
    "planned",
    [
        ("merge_group", "true", "4"),
        ("push", "true", "4"),
        ("pull_request", "false", "0"),
        ("pull_request", "true", "0"),
    ],
    ids=["merge-queue", "push", "not-adopted", "untouched"],
)
def test_the_summary_is_silent_on_a_language_that_was_not_due(
    language: str, planned: tuple[str, str, str], tmp_path: Path, env: support.Env
) -> None:
    """Skipped for another reason, so the switch is not blamed (#3059)."""
    assert not blamed(language, planned, tmp_path / "s", env=env)


def test_the_summary_step_runs_only_when_the_switch_is_off() -> None:
    """The step's own condition is the switch's."""
    assert ci_step(SWITCHED)["if"] == "${{ vars.GATE_MUTANTS == 'off' }}"
