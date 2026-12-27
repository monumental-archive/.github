"""What the org hands `stele derive`, and asks of it, stated once (#3218).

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

A COMMIT MESSAGE is the engine's to read (`stele derive commit`), and
`commit` is the one asker: `break:check` reads whether the message
declares a break, and `belt squash-message` whether a footer the
changelog prints was cut (#3277). No rule of what a header or a footer
is stands in the belt.

Imported, never run; stdlib only.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import TYPE_CHECKING

from belt import findings, stele_findings
from belt.release.notes import GROUPS, ORDER

if TYPE_CHECKING:
    from pathlib import Path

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


def commit(message: Path) -> list[str]:
    """Ask stele what it reads in the commit message a file holds.

    Returns:
        The `key=value` lines it answers, in its order.

    Raises:
        findings.RefusedError: there is no stele on PATH, or it failed:
            its status and its own words.

    """
    if shutil.which("stele") is None:
        raise findings.RefusedError(stele_findings.NO_STELE)
    done = subprocess.run(
        ["stele", "derive", "commit", "--message-file", str(message)],
        capture_output=True,
    )
    if done.returncode != 0:
        raise findings.RefusedError(
            f"stele derive commit exited {done.returncode}",
            os.fsdecode(done.stderr).splitlines(),
            status=done.returncode,
        )
    return os.fsdecode(done.stdout).splitlines()
