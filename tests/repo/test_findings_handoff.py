"""The canon's own workflows hand their findings on (#1933).

The checker and its planted rows are
tests/unit/test_findings_handoff.py's; these read the canon's tree.
"""

from tests.repo import support as repo_support
from tests.unit.test_findings_handoff import population, problems

CANON = repo_support.CANON


def test_every_job_hands_its_findings_on() -> None:
    """Every job uploads as its last step; every report reads them."""
    assert problems(CANON) == []


def test_the_set_is_the_reporting_workflows() -> None:
    """The computation reaches a direct workflow, a callee and a stub."""
    names = {p.name for p in population(CANON)}
    assert "slsa.yml" in names
    assert "repo-mutants.yml" in names
    assert "self-records.yml" in names
    assert "gate.yml" not in names
