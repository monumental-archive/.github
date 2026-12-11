"""The canon's own files, read by the `run:` block reader (#1352, #394, #2706).

A row here reads a tracked file of the canon's tree: its one folded
`run:` block, read and weighed, and the real `lint:badges` task file,
whose derivation runs without a nested mise. The reader's own rows are
tests/unit/test_embedded_shell.py's.
"""

from belt import embedded_shell as es
from tests.repo import support as repo_support

# lint:badges never runs fix:badges through a nested mise (#394): the
# derivation is `belt badges` (belt/badges.py), which both tasks start.
# These rows run the check over the REAL task file, as it is and with
# #394's old line put back.
BADGES = repo_support.task_file("lint:badges")
BADGES_NOW = (
    '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}" badges lint\n'
)
BADGES_OLD = "mise run fix:badges > /dev/null\n"


def test_mint_doi_folded_block_is_seen() -> None:
    """The canon's one `>-` block is read and counted (3 lines)."""
    path = repo_support.CANON / ".github" / "workflows" / "mint-doi.yml"
    found = [r for r in es.runs(path) if r.style == es.FOLDED]
    weighed = [(r.name, es.weight(r.source)) for r in found]
    assert weighed == [("Deposit, then publish — the DOI names the released bytes", 3)]


def badges_findings(source: str) -> list[str]:
    """Run the check over lint:badges' file holding `source`.

    Returns:
        The findings.

    """
    body = es.TaskBody("mise/config.toml", "lint:badges", BADGES, source)
    return es.nested([body])


def test_the_belt_as_it_is_runs_the_derivation_directly() -> None:
    """The real file starts the belt's derivation, and the check is silent."""
    source = BADGES.read_text()
    assert badges_findings(source) == []
    assert source.count(BADGES_NOW) == 1


def test_the_old_nested_call_is_named() -> None:
    """#394's line, back in the real file, is refused by task name."""
    source = BADGES.read_text().replace(BADGES_NOW, BADGES_OLD)
    found = badges_findings(source)
    assert len(found) == 1, found
    assert ": lint:badges: the task executes `mise run` — a nested mise" in found[0]
