"""The crates.io sparse-index path rule, once (#1383).

Every bucket of cargo's layout, read against paths the index host
serves: `ed/tf/edtf-core` is testdata/release's captured record, and
`3/s/syn`, `2/cc`, `1/a` are the host's own short-name buckets.
"""

import pytest

from belt import crates_index, findings


# cargo's index layout, bucket by bucket.
@pytest.mark.parametrize(
    ("name", "want"),
    [
        ("a", "1/a"),
        ("cc", "2/cc"),
        ("syn", "3/s/syn"),
        ("serde", "se/rd/serde"),
        ("edtf-core", "ed/tf/edtf-core"),
        ("lab-core", "la/b-/lab-core"),
    ],
)
def test_each_bucket(name: str, want: str) -> None:
    """One, two, three, and four or more characters."""
    assert want == crates_index.index_path(name)


def test_the_name_is_lowercased() -> None:
    """The index files a crate under its lowercased name."""
    assert crates_index.index_path("EDTF-Core") == "ed/tf/edtf-core"
    assert crates_index.index_path("Syn") == "3/s/syn"


def test_an_empty_name_has_no_record() -> None:
    """An empty name is refused, never placed at `0/`."""
    said = r"^crate '': a crate with no name has no index record$"
    with pytest.raises(findings.RefusedError, match=said):
        crates_index.index_path("")


def test_the_url_is_the_host_and_the_path() -> None:
    """The record's URL, as both readers ask for it."""
    assert (
        crates_index.index_url("edtf-core") == "https://index.crates.io/ed/tf/edtf-core"
    )
