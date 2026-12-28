"""report_job's helpers, shared by both suites (#2706).

tests/unit/test_report_job.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

from __future__ import annotations

import re
from pathlib import Path

from belt import decoded, workflow_yaml

WORKFLOWS = Path(".github") / "workflows"
TEMPLATES = Path("workflow-templates")
LOCAL = re.compile(r"^\$/\.github/workflows/([^/@]+)$")
REMOTE = re.compile(r"^[^/]+/\.github/\.github/workflows/([^/@]+)@")
GRANTS = {"issues": "write", "actions": "read", "checks": "read"}
ALWAYS = "${{ always() }}"
NOT_CANCELLED = "${{ !cancelled() }}"
HELPER = ".github/actions/standing-issue"
Mapping = dict[str, object]


def helper(step: Mapping) -> bool:
    """Say whether a step is the standing-issue action, by `$/` or a pin.

    Returns:
        True when its `uses:` names the action (#2224).

    """
    used = step.get("uses")
    return isinstance(used, str) and (
        used.endswith(f"/{HELPER}") or f"/{HELPER}@" in used
    )


def scheduled(document: Mapping) -> bool:
    """Say whether a workflow has a `schedule:` trigger.

    Returns:
        True when `on:` names `schedule`.

    """
    on = document.get("on")
    if isinstance(on, str):
        return on == "schedule"
    if decoded.is_array(on):
        return "schedule" in on
    return decoded.is_object(on) and "schedule" in on


def callee(job: Mapping) -> str | None:
    """Name the canon workflow a job calls, if it calls one.

    Returns:
        The file name under .github/workflows/, or None.

    """
    uses = job.get("uses")
    if not isinstance(uses, str):
        return None
    match = LOCAL.match(uses) or REMOTE.match(uses)
    return match.group(1) if match else None


def population(root: Path) -> tuple[list[Path], list[tuple[Path, str]]]:
    """Compute the workflows that must report, and the stubs that must grant.

    Returns:
        The workflows that end with `report`, and each (stub, job) that
        calls one of them on a schedule.

    """
    targets: set[Path] = set()
    stubs: list[tuple[Path, str]] = []
    files = sorted((root / WORKFLOWS).glob("*.yml")) + sorted(
        (root / TEMPLATES).glob("*.yml")
    )
    for path in files:
        document = workflow_yaml.document(path)
        if not scheduled(document):
            continue
        own = False
        for name, job in workflow_yaml.jobs(document).items():
            called = callee(job)
            if called is None:
                own = True
                continue
            targets.add(root / WORKFLOWS / called)
            stubs.append((path, name))
        if own:
            targets.add(path)
    return sorted(targets), stubs


def waited_for(jobs: dict[str, dict[str, object]], name: str) -> set[object]:
    """Follow a job's `needs:`, and the `needs:` of each job it names.

    Returns:
        Every job that ends before this one starts.

    """
    needs = jobs[name].get("needs", [])
    named = [needs] if isinstance(needs, str) else decoded.as_array(needs, "needs")
    reached = set(named)
    for each in named:
        reached |= waited_for(jobs, decoded.as_str(each, "needs"))
    return reached


def report_problems(path: Path) -> list[str]:
    """Check one workflow's `report` job.

    Returns:
        One message per way the job is not as built; empty when it is.

    """
    jobs = workflow_yaml.jobs(workflow_yaml.document(path))
    names = list(jobs)
    if not names or names[-1] != "report":
        return [
            f"{path.name}: the last job is not `report` (it is {names[-1:] or 'none'})"
        ]
    job = jobs["report"]
    problems: list[str] = []
    reached = waited_for(jobs, "report")
    missing = [n for n in names[:-1] if n not in reached]
    if missing:
        problems.append(f"{path.name}: report's needs: reaches no {', '.join(missing)}")
    if job.get("if") != ALWAYS:
        problems.append(f"{path.name}: report runs if: {job.get('if')!r}, not {ALWAYS}")
    steps = [s for s in workflow_yaml.steps(job) if helper(s)]
    if not steps:
        problems.append(f"{path.name}: report runs no {HELPER}")
    elif any(s.get("if") != NOT_CANCELLED for s in steps):
        problems.append(
            f"{path.name}: report's {HELPER} step is not if: {NOT_CANCELLED}"
        )
    problems += grant_problems(path, "report", job)
    return problems


def grant_problems(path: Path, name: str, job: Mapping) -> list[str]:
    """Check a job holds the report's grants.

    Returns:
        One message per grant the job does not hold.

    """
    granted = decoded.as_object(job.get("permissions") or {}, f"{name}: permissions")
    return [
        f"{path.name}: {name} does not grant {key}: {level}"
        for key, level in GRANTS.items()
        if granted.get(key) not in {level, "write"}
    ]


def problems(root: Path) -> list[str]:
    """Check every scheduled workflow and stub under a tree.

    Returns:
        Every message, in file order.

    """
    targets, stubs = population(root)
    found: list[str] = []
    for path in targets:
        found += report_problems(path)
    for path, name in stubs:
        job = workflow_yaml.jobs(workflow_yaml.document(path))[name]
        found += grant_problems(path, name, job)
    return found
