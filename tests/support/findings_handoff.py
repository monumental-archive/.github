"""findings_handoff's helpers, shared by both suites (#2706).

tests/unit/test_findings_handoff.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

from __future__ import annotations

from pathlib import Path

from belt import decoded, workflow_yaml

WORKFLOWS = Path(".github") / "workflows"
HELPER = ".github/actions/standing-issue"
HANDOFF = "$/.github/actions/findings"
ACTION = Path(".github") / "actions" / "findings" / "action.yml"
# Its publish refuses a job that uses an action outside its own list, and
# the job that runs it runs no belt command and records nothing.
SCORECARD = "ossf/scorecard-action@"
DOWNLOAD = "actions/download-artifact@"
ALWAYS = "${{ always() }}"
PATTERN = "findings-*"
DOWNLOAD_PATH = "${{ runner.temp }}/findings"
NOT_LAST = "the findings hand-off is not the job's last step"
Step = dict[str, object]


def uses(step: Step, action: str) -> bool:
    """Say whether a step uses an action, named as `uses:` begins.

    Returns:
        True when its `uses:` names the action.

    """
    used = step.get("uses")
    return isinstance(used, str) and used.startswith(action)


def helper(step: Step) -> bool:
    """Say whether a step is the standing-issue action, by `$/` or a pin.

    Returns:
        True when its `uses:` names the action.

    """
    used = step.get("uses")
    return isinstance(used, str) and (
        used.endswith(f"/{HELPER}") or f"/{HELPER}@" in used
    )


def given(step: Step) -> dict[str, object]:
    """Read a step's `with:` inputs.

    Returns:
        The mapping, empty without one.

    """
    return decoded.as_object(step.get("with") or {}, "with")


def population(root: Path) -> list[Path]:
    """Compute the workflows whose report job runs the helper.

    Returns:
        Each workflow file under the tree, in name order.

    """
    found = []
    for path in sorted((root / WORKFLOWS).glob("*.yml")):
        jobs = workflow_yaml.jobs(workflow_yaml.document(path))
        report = jobs.get("report")
        if report is None:
            continue
        if any(helper(s) for s in workflow_yaml.steps(report)):
            found.append(path)
    return found


def handoff_problems(where: str, steps: list[Step]) -> list[str]:
    """Check a job ends by handing on its findings, or may not.

    Returns:
        One message per way the job is not as built; empty when it is.

    """
    handoffs = [i for i, s in enumerate(steps) if uses(s, HANDOFF)]
    if any(uses(s, SCORECARD) for s in steps):
        return [f"{where}: {SCORECARD} refuses {HANDOFF}"] if handoffs else []
    if not handoffs:
        return [f"{where}: does not use {HANDOFF}"]
    if handoffs != [len(steps) - 1]:
        return [f"{where}: {NOT_LAST}"]
    if steps[-1].get("if") != ALWAYS:
        return [f"{where}: the findings hand-off is not if: {ALWAYS}"]
    return []


def action_problems(action: dict[str, object]) -> list[str]:
    """Check each step of the hand-off runs whatever the job's status.

    Returns:
        One message per step a failed or cut-off job would skip.

    """
    return [
        f"{ACTION}: {step.get('name')} is not if: {ALWAYS}"
        for step in workflow_yaml.steps(decoded.as_object(action.get("runs"), "runs"))
        if step.get("if") != ALWAYS
    ]


def download_problems(where: str, steps: list[Step]) -> list[str]:
    """Check the report job collects every job's findings and reads them.

    Returns:
        One message per way the job is not as built; empty when it is.

    """
    found = next(i for i, s in enumerate(steps) if helper(s))
    downloads = [
        i
        for i, s in enumerate(steps[:found])
        if uses(s, DOWNLOAD) and given(s).get("pattern") == PATTERN
    ]
    problems = []
    if not downloads:
        problems.append(f"{where}: downloads no {PATTERN} before {HELPER}")
    else:
        inputs = given(steps[downloads[-1]])
        if inputs.get("merge-multiple") is not True:
            problems.append(f"{where}: the findings download does not merge-multiple")
        if inputs.get("path") != DOWNLOAD_PATH:
            problems.append(
                f"{where}: the findings download's path is not {DOWNLOAD_PATH}"
            )
    if given(steps[found]).get("findings") != DOWNLOAD_PATH:
        problems.append(f"{where}: {HELPER} is not given findings: {DOWNLOAD_PATH}")
    return problems


def problems(root: Path) -> list[str]:
    """Check every workflow whose report job runs the helper.

    Returns:
        Every message, in file and job order.

    """
    found: list[str] = []
    for path in population(root):
        for name, job in workflow_yaml.jobs(workflow_yaml.document(path)).items():
            steps = workflow_yaml.steps(job)
            where = f"{path.name}: {name}"
            if name == "report":
                found += download_problems(where, steps)
            elif steps and not any(helper(s) for s in steps):
                found += handoff_problems(where, steps)
    return found
