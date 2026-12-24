"""The canon's one folded `run:` block, as the reader reads it (#1352, #2706).

It reads a tracked file of the canon's tree. The reader's own rows are
tests/unit/test_run_values.py's.
"""

from belt import run_values, shell_ceiling
from tests.repo import support as repo_support


def test_mint_doi_folded_block_is_seen() -> None:
    """The canon's one `>-` block is read and counted (3 lines)."""
    path = repo_support.CANON / ".github" / "workflows" / "mint-doi.yml"
    found = [r for r in run_values.runs(path) if r.style == run_values.FOLDED]
    weighed = [(r.name, shell_ceiling.weight(r.source)) for r in found]
    assert weighed == [("Deposit, then publish — the DOI names the released bytes", 3)]
