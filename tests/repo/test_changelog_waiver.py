"""The delivered rumdl config exempts a changelog from line length (#3278).

The release path writes a changelog's entries from commit messages, one
line each, and they run past rumdl's 80 columns. mise/rumdl.toml turns
MD013 off for every CHANGELOG.md, so a changelog needs no comment of its
own (#173 had put one in the scaffold's).

Each row writes a heading and one real release section of this
repository's CHANGELOG.md, and runs rumdl, as lint:markdown does, with
the delivered config: as CHANGELOG.md it is clean, and under another
name the same text is a finding. The section is v1.23.1's, because rumdl
already passes a long line whose overflow is the pull request link: its
entry for #353 runs 148 columns with the subject alone past 80.
"""

from __future__ import annotations

import re
import subprocess
from typing import TYPE_CHECKING

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

SECTION = "1.23.1"


def section() -> str:
    """Read one release section of this repository's CHANGELOG.md.

    Returns:
        From SECTION's `## [` heading up to the next heading.

    """
    text = (repo_support.CANON / "CHANGELOG.md").read_text()
    starts = [m.start() for m in re.finditer(r"^## \[", text, flags=re.MULTILINE)]
    head = text.index(f"## [{SECTION}]")
    return text[head : min(s for s in starts if s > head)]


def linted(tree: Path, name: str, env: support.Env) -> subprocess.CompletedProcess[str]:
    """Write the section under a bare heading as `name`, and lint it.

    Returns:
        The finished rumdl, its report on stdout.

    """
    (tree / name).write_text(f"# Changelog\n\n{section().rstrip('\n')}\n")
    config = str(repo_support.MISE / "rumdl.toml")
    return subprocess.run(
        ["rumdl", "check", "--config", config, name],
        cwd=tree,
        env=env(),
        capture_output=True,
        text=True,
    )


def test_a_release_section_in_a_bare_changelog_lints_clean(
    tmp_path: Path, env: support.Env
) -> None:
    """No finding on a long entry, with no comment in the file."""
    done = linted(tmp_path, "CHANGELOG.md", env)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_same_section_under_another_name_is_a_finding(
    tmp_path: Path, env: support.Env
) -> None:
    """The same text as NOTES.md is red on line length, and on nothing else."""
    done = linted(tmp_path, "NOTES.md", env)
    assert done.returncode == 1, done.stdout + done.stderr
    assert set(re.findall(r"\[(MD\d+)\]", done.stdout)) == {"MD013"}
