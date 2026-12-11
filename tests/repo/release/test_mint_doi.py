"""mint_doi on the canon's own CITATION.cff, the live file (#1365, #2706).

The mint's rows are tests/unit/release/test_mint_doi.py's, on a
recorded copy of the file. This row reads the canon's tracked
CITATION.cff as it is today: it must read as itself.
"""

from belt.release import mint_doi
from tests.repo import support as repo_support


def test_the_canons_own_citation() -> None:
    """The canon's own CITATION.cff reads as itself."""
    got = mint_doi.read_citation((repo_support.CANON / "CITATION.cff").read_text())
    assert got.creators == ["Allen, Carl"]
    assert got.licence == "0BSD"
    assert got.concept_doi == "10.5281/zenodo.21913604"
