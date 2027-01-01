"""belt/audit_legs.py on the canon's own tree, and a job it answers for.

The helper on the trees the scheduled runs meet is
tests/unit/test_audit_legs.py's (#1891, #2885); here it runs in the
canon's tree, and repo-deep-tests.yml's `rust-properties`, `speed` and
`typescript-properties` jobs are held to the outputs they read and the
audit each runs (#1930, #3296, #3057).
"""

from typing import TYPE_CHECKING

import pytest

from belt import audit_legs, decoded, workflow_yaml
from tests.repo import support as repo_support
from tests.support.audit_legs import applies

if TYPE_CHECKING:
    from tests.support.workflow_command import Runner

WORKFLOWS = repo_support.CANON / ".github" / "workflows"

Document = dict[str, object]


def needs_of(job: Document) -> list[str]:
    """Read a job's `needs`, a string or a list.

    Returns:
        The job ids it needs.

    """
    needs = job.get("needs", [])
    if isinstance(needs, str):
        return [needs]
    return [decoded.as_str(n, "needs") for n in decoded.as_array(needs, "needs")]


def condition(job: Document) -> str:
    """Read a job's `if:` without its `${{ }}`.

    Returns:
        The expression, "" where the job has none.

    """
    text = decoded.as_str(job.get("if", ""), "if").strip()
    return text.removeprefix("${{").removesuffix("}}").strip()


# The helper on the canon's own tree.
@pytest.mark.parametrize(
    ("job", "want"),
    [
        ("python-properties", True),
        ("lock-idempotent", True),
        ("bestpractices", True),
        ("deny", False),
        ("std-replacements", False),
        ("go-vulns", False),
        ("fuzz-build", False),
        ("fuzz", False),
        ("coverage-branches", False),
        ("coverage-go-branches", False),
        ("typescript-properties", False),
        ("speed", False),
    ],
)
def test_the_canon_tree(
    *,
    job: str,
    want: bool,
    runner: Runner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The canon has Python properties, workflows and a lock; no Rust or Go."""
    monkeypatch.chdir(repo_support.CANON)
    got: dict[str, bool] = {}
    for workflow in audit_legs.ASKS:
        assert audit_legs.main([workflow]) == 0
        got.update(applies(runner.outputs()))
    assert want == got[job]


@pytest.mark.parametrize("name", ["rust-properties", "speed"])
def test_the_job_is_gated_and_runs_the_audit(name: str) -> None:
    """repo-deep-tests.yml's job reads the output and runs the task."""
    document = workflow_yaml.document(WORKFLOWS / "repo-deep-tests.yml")
    jobs = workflow_yaml.jobs(document)
    outputs = decoded.as_object(jobs["applies"]["outputs"], "outputs")
    assert outputs[name] == f"${{{{ steps.applies.outputs.{name} }}}}"
    job = jobs[name]
    assert condition(job) == f"needs.applies.outputs.{name} != 'false'"
    assert "applies" in needs_of(job)
    runs = [
        decoded.as_str(step.get("run", ""), "run") for step in workflow_yaml.steps(job)
    ]
    assert f"mise run audit:{name}" in runs
    assert name in needs_of(jobs["report"])


def test_the_typescript_job_is_dealt_by_the_plan() -> None:
    """A matrix of the plan's shards, each named to the audit."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOWS / "repo-deep-tests.yml"))
    job = jobs["typescript-properties"]
    strategy = decoded.as_object(job["strategy"], "strategy")
    assert strategy["fail-fast"] is False
    matrix = decoded.as_object(strategy["matrix"], "matrix")
    planned = "needs.applies.outputs.typescript"
    assert matrix == {"shard": f"${{{{ fromJSON({planned}-shards) }}}}"}
    share = f"${{{{ matrix.shard }}}}/${{{{ {planned}-of }}}}"
    assert decoded.as_object(job["env"], "env")["ORG_SHARD"] == share
    assert decoded.as_str(job["name"], "name").endswith(f"({share})")
    runs = [step.get("run") for step in workflow_yaml.steps(job)]
    assert "mise run audit:typescript-properties" in runs
    outputs = decoded.as_object(jobs["applies"]["outputs"], "outputs")
    for name in ("typescript-shards", "typescript-of"):
        assert outputs[name] == f"${{{{ steps.shards.outputs.{name} }}}}"
