"""vex-attest.yml's plan step starts `belt vex-decisions` (#2191, #1615).

The push branch reads the decisions through the command and holds no
diff of its own, so the gate's count and the signing list are one. Read
from the canon's tracked workflow; the command's rows are
tests/unit/test_vex_decisions.py's.
"""

from belt import vex_one_per_merge
from tests.repo import support as repo_support


def test_the_step_starts_the_command_and_holds_no_git_diff() -> None:
    """The collect step starts `belt vex-decisions`; `git diff` is gone."""
    workflow = (repo_support.CANON / ".github/workflows/vex-attest.yml").read_text()
    start = workflow.index("        id: collect\n")
    step = workflow[start : workflow.index("\n  sign-vex:", start)]
    assert '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" vex-decisions --before' in step
    assert "git diff" not in step
    assert vex_one_per_merge.SENTENCE not in workflow
