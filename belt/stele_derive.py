"""What the org hands `stele derive`, stated once (#3218).

Four commands ask the release engine for a version: `belt
prepare-release` and `belt tag-release` (`release-plan`), `belt
release-preview` (`version`) and `belt version-mirrors` (`bump
--check`). An argument that changes the version, handed by one and not
by another, derives two versions from one tree, so each takes its
arguments from here.

A COMPATIBILITY RECORD is a tracked file whose name contains
`.snapshot.`: one promise a line, and a release that lost a line since
the last one is a major, whatever its commits were typed. The name is
the whole declaration (CONTRIBUTING.md): `RECORDS` is the git pathspec
that reads it, the engine's here and `break:check`'s
(belt/break_check.py), so a pull request and a release hold the same
files.

Imported, never run; stdlib only.
"""

from belt.release.notes import GROUPS, ORDER

# Every compatibility record, at the root and at any depth.
RECORDS = ":(glob)**/*.snapshot.*"


def version_args() -> list[str]:
    """Name the arguments that decide the version.

    Returns:
        The arguments every `stele derive` that derives a version takes.

    """
    return ["--compat-record", RECORDS]


def notes_args(repo: str) -> list[str]:
    """Name the arguments that render a repository's release notes.

    Returns:
        The org's convention (belt/release/notes.py) and the prefixes of
        the repository's links.

    """
    url = f"https://github.com/{repo}"
    return [
        "--groups",
        GROUPS,
        "--group-order",
        ORDER,
        "--breaking-group",
        "Breaking",
        "--compare-url",
        f"{url}/compare/",
        "--release-url",
        f"{url}/releases/tag/",
        "--pull-url",
        f"{url}/pull/",
    ]
