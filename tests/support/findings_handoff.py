"""findings_handoff's helpers, shared by both suites (#2706).

tests/unit/test_findings_handoff.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

from __future__ import annotations

from pathlib import Path

from belt import decoded, workflow_yaml

WORKFLOWS = Path(".github") / "workflows"
HELPER = ".github/actions/standing-issue"
UPLOAD = "actions/upload-artifact@"
DOWNLOAD = "actions/download-artifact@"
NOT_CANCELLED = "${{ !cancelled() }}"
NAME = "findings-${{ github.job }}-${{ strategy.job-index }}"
UPLOAD_PATH = "${{ runner.temp }}/findings/"
PATTERN = "findings-*"
DOWNLOAD_PATH = "${{ runner.temp }}/findings"
NOT_LAST = "the findings upload is not the job's last step"
Step = dict[str, object]


def uses(step: Step, action: str) -> bool:
    """Say whether a step uses an action, at any pin.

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


def upload_problems(where: str, steps: list[Step]) -> list[str]:
    """Check a job ends by handing on its findings.

    The upload is the step that uploads under the findings name or
    from the findings path, so one whose name or path differs is still
    found, and said.

    Returns:
        One message per way the job is not as built; empty when it is.

    """
    uploads = [
        i
        for i, s in enumerate(steps)
        if uses(s, UPLOAD)
        and (given(s).get("name") == NAME or given(s).get("path") == UPLOAD_PATH)
    ]
    if not uploads:
        return [f"{where}: uploads no {NAME}"]
    if uploads[-1] != len(steps) - 1:
        return [f"{where}: {NOT_LAST}"]
    step = steps[uploads[-1]]
    problems = []
    if given(step).get("name") != NAME:
        problems.append(f"{where}: the findings upload's name is not {NAME}")
    if given(step).get("path") != UPLOAD_PATH:
        problems.append(f"{where}: the findings upload's path is not {UPLOAD_PATH}")
    if step.get("if") != NOT_CANCELLED:
        problems.append(f"{where}: the findings upload is not if: {NOT_CANCELLED}")
    return problems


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
                found += upload_problems(where, steps)
    return found
