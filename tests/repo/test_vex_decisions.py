"""vex-attest.yml's plan step starts `belt vex-decisions` (#2191, #1615).

The push branch reads the decisions through the command and holds no
diff of its own, so the gate's count and the signing list are one. Read
from the canon's tracked workflow; the command's rows are
tests/unit/test_vex_decisions.py's.
"""

import json
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded, vex_one_per_merge, workflow_yaml
from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support.workflow_command import read_back

if TYPE_CHECKING:
    from pathlib import Path

WORKFLOW = repo_support.CANON / ".github/workflows/vex-attest.yml"


def test_the_step_starts_the_command_and_holds_no_git_diff() -> None:
    """The collect step starts `belt vex-decisions`; `git diff` is gone."""
    workflow = WORKFLOW.read_text()
    start = workflow.index("        id: collect\n")
    step = workflow[start : workflow.index("\n  sign-vex:", start)]
    assert 'python -I "${CANON_PATH:?}" vex-decisions --before' in step
    assert "git diff" not in step
    assert vex_one_per_merge.SENTENCE not in workflow


@pytest.mark.parametrize("refused", [[], ["b"], ["a\nmatrix=[]", "c d"]])
def test_a_refused_decisions_name_cannot_choose_what_is_signed(
    refused: list[str], tmp_path: Path
) -> None:
    """The step's own filter, over a plan refusing these decisions (#3700)."""
    cell = {"decision": "d", "slug": "s", "subjects": "x  y", "predicate": "{}"}
    plan = {"cells": [cell], "refused": [{"decision": name} for name in refused]}
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    steps = workflow_yaml.steps(
        workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))["plan"]
    )
    [collect] = [step for step in steps if step.get("id") == "collect"]
    filters = decoded.as_str(decoded.as_object(collect["env"], "env")["OUTPUTS"], "it")
    assert decoded.as_str(collect["run"], "run").endswith(
        'jq -r "${OUTPUTS}" plan.json >> "${GITHUB_OUTPUT}"\n'
    )
    done = subprocess.run(
        [support.tool("jq"), "-r", filters, str(tmp_path / "plan.json")],
        check=True,
        capture_output=True,
        text=True,
    )
    name, matrix, *rest = [part for pair in read_back(done.stdout) for part in pair]
    planned = decoded.load_json(matrix.encode())
    assert (name, planned) == ("matrix", {"include": [cell]})
    assert rest == [
        "refusals",
        json.dumps(refused, separators=(",", ":")),
        "any",
        "true",
    ]


def test_the_refusals_job_runs_for_a_refusal_alone() -> None:
    """Neither an empty list nor a plan that read no decision reddens the run."""
    job = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))["refusals"]
    read = "needs.plan.outputs.refusals"
    assert job["if"] == f"${{{{ always() && {read} != '' && {read} != '[]' }}}}"
