"""The gate's merge-group step as ci.yml writes it (#1422, #2454).

The repository row of tests/unit/test_queue_head.py: one gate step
starts `queue-head`, on the merge group only, on one line, with the
job's token alone in its environment.
"""

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support

CI = repo_support.CANON / ".github" / "workflows" / "ci.yml"


def test_the_step_runs_on_merge_group_only_as_one_line() -> None:
    """One gate step calls the helper; its `if:` and `run:` are held."""
    gate = workflow_yaml.jobs(workflow_yaml.document(CI))["gate"]
    found = [
        (i, s)
        for i, s in enumerate(workflow_yaml.steps(gate))
        if "queue-head" in repo_support.launched(str(s.get("run", "")))
    ]
    assert len(found) == 1, found
    ((at, step),) = found
    # Once per run: the gate's lint leg (#1740), its first shard (#2049).
    assert step.get("if") == (
        "${{ matrix.task == 'ci:lint' && matrix.shard == 1"
        " && github.event_name == 'merge_group' }}"
    )
    (run,) = [r for r in workflow_yaml.runs(CI) if r.path == f"jobs/gate/steps/{at}"]
    assert run.text == "mise run belt -- queue-head"
    # The group comes from the event file (#2454): of what the helper reads,
    # the token alone is set. It runs before the tool cache is restored, so
    # it installs nothing (#3460).
    env = decoded.as_object(step["env"], "env")
    assert env == {
        "ORG_QUEUE_TOKEN": "${{ github.token }}",
        "MISE_TASK_RUN_AUTO_INSTALL": "false",
    }
