"""The laws `belt badges` holds to the canon's own files (#1923, #2706).

What the command does with a tree is tests/unit/test_badges.py's, on
stubs built there. A row here reads the live templates a
repository's workflows are written from, so neither they nor the canon's
policy can drift from what the module reads.
"""

from typing import TYPE_CHECKING

import pytest

from belt import badges
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

TEMPLATES = repo_support.CANON / "workflow-templates"


@pytest.fixture
def _copied(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stand a row in a repository that holds the canon's templates."""
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    for name in ("ci.yml", "publish.yml", "continuous.yml"):
        (workflows / name).write_bytes((TEMPLATES / name).read_bytes())
    (tmp_path / "REUSE.toml").write_text(
        'version = 1\nSPDX-PackageDownloadLocation = "https://github.com/o/Copied"\n'
        '[[annotations]]\npath = "**"\nSPDX-License-Identifier = "0BSD"\n'
    )
    (tmp_path / ".badge-states").write_text("crates a-crate\n")
    (tmp_path / ".coverage-floor").write_text("80\n")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)


@pytest.mark.usefixtures("_copied")
def test_the_templates_feed_the_shields_they_are_read_for() -> None:
    """Each template's lines are found: gate, coverage, crate and image."""
    alts = [line.partition("]")[0].removeprefix("[![") for line in badges.derive()]
    assert [alt for alt in alts if not alt.startswith("<!--")] == [
        "ci",
        "license",
        "coverage",
        "crates.io",
        "docs.rs",
        "ghcr copied",
        "fair-software",
    ]
