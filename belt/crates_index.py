"""The crates.io sparse index: where a crate's record lives, once (#1383).

Two readers ask the index whether a crate is published: the crates
publisher (belt/release/publish_crates.py), resuming a release crate by crate,
and audit:semver (belt/semver_audit.py), asking whether a crate has a
baseline to judge against. Each used to carry its own copy of the path
rule, and a copy that drifted would read a published crate as absent —
for the publisher, a crate uploaded twice; for the audit, a crate never
judged.

The rule is cargo's index format: the name lowercased, then by length
`1/<n>`, `2/<n>`, `3/<first char>/<n>`, else `<n[0:2]>/<n[2:4]>/<n>`. The
file at that path is one JSON object per published version.
"""

from belt import findings

INDEX = "https://index.crates.io"


def index_path(name: str) -> str:
    """Place a crate's record in the sparse index.

    Args:
        name: the crate name, as cargo reports it.

    Returns:
        The record's path under the index root.

    Raises:
        findings.RefusedError: the name is empty, which has no record.

    """
    lower = name.lower()
    match len(lower):
        case 0:
            raise findings.RefusedError(
                f"crate {name!r}: a crate with no name has no index record"
            )
        case 1 | 2:
            return f"{len(lower)}/{lower}"
        case 3:
            return f"3/{lower[0]}/{lower}"
        case _:
            return f"{lower[0:2]}/{lower[2:4]}/{lower}"


def index_url(name: str) -> str:
    """Name the full URL of a crate's record.

    Returns:
        The index host's URL for the record.

    """
    return f"{INDEX}/{index_path(name)}"
