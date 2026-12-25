"""repo-dependencies.yml's shape for `belt propose-mise-lock` (#2728).

Read from the canon's own workflows: only `propose-lock` mints a token,
it checks out nothing and runs nothing but the command, it waits on a
staged lock on the default branch only, the audit hands its locks to
it, and both canon callers pass the key. The command's own rows are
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
LAUNCH = '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" propose-mise-lock '
STAGED_IF = "${{ steps.staged.outputs.staged == 'true' }}"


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


def test_only_propose_lock_mints_and_reads_the_key() -> None:
    """No other job mints a token or reads the release App's key."""
    minting = sorted(
        name
        for name, job in jobs().items()
        for s in workflow_yaml.steps(job)
        if "create-github-app-token" in str(s.get("uses", ""))
    )
    assert minting == ["propose-lock"]
    reading = sorted(
        name for name, job in jobs().items() if "secrets.app-private-key" in str(job)
    )
    assert reading == ["propose-lock"]
    lock = jobs()["lock-idempotent"]
    assert "permissions" not in lock
    assert "secrets." not in str(lock)


def test_propose_lock_runs_only_the_canon_and_no_repository_code() -> None:
    """No checkout, no mise; every run is this command; the mint follows check."""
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
    assert said.index("Refuse any entry that is no mise.lock") < said.index(
        "Mint the proposal token"
    )
    assert decoded.as_object(job["permissions"], "permissions") == {"contents": "read"}


def test_propose_lock_waits_on_staged_on_the_default_branch_only() -> None:
    """It runs whenever the audit ran, on the default branch; staged gates the rest."""
    job = jobs()["propose-lock"]
    assert job["needs"] == "lock-idempotent"
    assert " ".join(decoded.as_str(job["if"], "if").split()) == (
        "${{ !cancelled() && needs.lock-idempotent.result != 'skipped'"
        " && github.ref_name == github.event.repository.default_branch }}"
    )
    steps = workflow_yaml.steps(job)
    said = names(job)
    reader = steps[said.index("Read whether there is a lock to propose")]
    assert reader["id"] == "staged"
    assert decoded.as_str(reader["run"], "run") == f"{LAUNCH}staged"
    env = decoded.as_object(reader["env"], "env")
    assert env["KEY_PASSED"] == "${{ secrets.app-private-key != '' }}"
    gated = [n for n, s in zip(said, steps, strict=True) if s.get("if") == STAGED_IF]
    assert gated == [
        "Refuse any entry that is no mise.lock",
        "Mint the proposal token",
        "Commit the locks to mise-lock and open its pull request",
    ]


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
    """The canon's own stub and the template pass the release App's key."""
    for caller in CALLERS:
        document = workflow_yaml.jobs(workflow_yaml.document(caller))
        secrets = decoded.as_object(document["dependencies"]["secrets"], "secrets")
        assert secrets == {
            "app-private-key": "${{ secrets.TAG_MINT_APP_PRIVATE_KEY }}"
        }, caller
