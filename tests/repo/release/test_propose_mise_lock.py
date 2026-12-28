"""repo-dependencies.yml's shape for `belt propose-mise-lock` (#2728).

Read from the canon's own workflows: only `propose-lock` and
`propose-lock-follow` mint a token. `propose-lock` checks out nothing
and runs nothing but the command, it waits on something to write, on the
default branch only, the audit hands its locks to it, and both canon
callers pass the key. The pair a pull request runs is
tests/repo/test_workflow_files.py's. The command's own rows are
tests/unit/release/test_propose_mise_lock.py's.
"""

from __future__ import annotations

import re

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support

WORKFLOWS = repo_support.CANON / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "repo-dependencies.yml"
CALLERS = (
    WORKFLOWS / "self-dependencies.yml",
    repo_support.CANON / "workflow-templates" / "dependencies.yml",
)
LAUNCH = 'python -I "${CANON_PATH:?}" propose-mise-lock '
WRITES_IF = "${{ steps.plan.outputs.writes == 'true' }}"
PLAN = "Work out what the proposal holds"
MINT = "Mint the proposal token"


def jobs() -> dict[str, dict[str, object]]:
    """Read repo-dependencies.yml's jobs.

    Returns:
        Each job by its id.

    """
    return workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))


def names(job: dict[str, object]) -> list[str]:
    """Name a job's steps, in order.

    Returns:
        Each step's name.

    """
    return [decoded.as_str(s.get("name"), "name") for s in workflow_yaml.steps(job)]


def test_only_the_propose_jobs_mint_and_read_the_key() -> None:
    """No other job mints a token or reads the propose App's key."""
    minting = sorted(
        name
        for name, job in jobs().items()
        for s in workflow_yaml.steps(job)
        if "create-github-app-token" in str(s.get("uses", ""))
    )
    assert minting == ["propose-lock", "propose-lock-follow"]
    reading = sorted(
        name
        for name, job in jobs().items()
        if "secrets.propose-app-private-key" in str(job)
    )
    assert reading == ["propose-lock", "propose-lock-follow"]
    lock = jobs()["lock-idempotent"]
    assert "permissions" not in lock
    assert "secrets." not in str(lock)


def test_propose_lock_runs_only_the_canon_and_no_repository_code() -> None:
    """No checkout, no mise; every run is this command; the mint follows plan."""
    job = jobs()["propose-lock"]
    steps = workflow_yaml.steps(job)
    allowed = (
        "$/.github/actions/canon",
        "actions/download-artifact@",
        "actions/create-github-app-token@",
        "$/.github/actions/findings",
    )
    for s in steps:
        uses = str(s.get("uses", ""))
        if uses:
            assert uses.startswith(allowed), uses
            continue
        run = decoded.as_str(s["run"], "run")
        assert re.search(r"\bmise\s", run) is None, run
        assert run.startswith(LAUNCH), run
    assert not any("actions/checkout@" in str(s.get("uses", "")) for s in steps)
    said = names(job)
    assert said.index(PLAN) < said.index(MINT)
    assert decoded.as_object(job["permissions"], "permissions") == {"contents": "read"}


def test_propose_lock_waits_on_a_plan_on_the_default_branch_only() -> None:
    """It runs whenever the audit ran, on the default branch; the plan gates it."""
    job = jobs()["propose-lock"]
    assert job["needs"] == "lock-idempotent"
    assert " ".join(decoded.as_str(job["if"], "if").split()) == (
        "${{ !cancelled() && needs.lock-idempotent.result != 'skipped'"
        " && github.ref_name == github.event.repository.default_branch }}"
    )
    steps = workflow_yaml.steps(job)
    said = names(job)
    plan = steps[said.index(PLAN)]
    assert plan["id"] == "plan"
    assert decoded.as_str(plan["run"], "run") == f"{LAUNCH}plan"
    # The plan's token is the job's own, never the App's.
    assert plan["env"] == repo_support.CANON_PATH | {
        "AUDIT": "${{ needs.lock-idempotent.result }}",
        "CANDIDATES": "${{ runner.temp }}/mise-lock/candidates",
        "DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}",
        "GH_TOKEN": "${{ github.token }}",
        "KEY_PASSED": "${{ secrets.propose-app-private-key != '' }}",
    }
    gated = [n for n, s in zip(said, steps, strict=True) if s.get("if") == WRITES_IF]
    assert gated == [MINT, "Rebuild mise-lock and its pull request, or close it"]


def test_the_audit_hands_its_locks_to_propose_lock() -> None:
    """LOCK_CANDIDATES set on the audit; one artifact up, the same one down."""
    temp = "${{ runner.temp }}"
    lock = jobs()["lock-idempotent"]
    audit = next(
        s
        for s in workflow_yaml.steps(lock)
        if s.get("run") == "mise run audit:lock-idempotent"
    )
    env = decoded.as_object(audit["env"], "env")
    assert env["LOCK_CANDIDATES"] == f"{temp}/mise-lock/candidates"
    upload = next(
        decoded.as_object(s["with"], "with")
        for s in workflow_yaml.steps(lock)
        if s.get("name") == "Hand the drifted locks to the propose-lock job"
    )
    assert upload["name"] == "mise-lock-candidates"
    assert upload["path"] == f"{temp}/mise-lock/"
    assert upload["if-no-files-found"] == "ignore"
    download = next(
        decoded.as_object(s["with"], "with")
        for s in workflow_yaml.steps(jobs()["propose-lock"])
        if "download-artifact" in str(s.get("uses", ""))
    )
    assert download == {
        "pattern": "mise-lock-candidates",
        "merge-multiple": True,
        "path": f"{temp}/mise-lock",
    }


def test_both_canon_callers_pass_the_key() -> None:
    """The canon's own stub and the template pass the propose App's key."""
    for caller in CALLERS:
        document = workflow_yaml.jobs(workflow_yaml.document(caller))
        secrets = decoded.as_object(document["dependencies"]["secrets"], "secrets")
        assert secrets == {
            "propose-app-private-key": "${{ secrets.PROPOSE_APP_PRIVATE_KEY }}"
        }, caller
