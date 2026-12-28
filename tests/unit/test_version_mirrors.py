"""lint:version-mirrors' one start of stele, belt/version_mirrors.py (#2706).

The skip, the refusal with no stele, the belt's real stele and the
usage error are the rows tests/unit/test_stele_commands.py shares with
release:preview. This one holds what is this command's alone: the words
stele is started with.
"""

from typing import TYPE_CHECKING

from belt import version_mirrors
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

RELEASE = ".github/workflows/release.yml"
STELE = """#!/bin/sh
printf '%s\\n' "$*"
exit 3
"""


def test_stele_checks_the_bump_of_this_repository(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One start, its words whole, its report and status the command's own."""
    tree = tmp_path / "tree"
    (tree / RELEASE).parent.mkdir(parents=True)
    (tree / RELEASE).write_text("x: 1\n")
    track(tree)
    monkeypatch.chdir(tree)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    monkeypatch.setenv("MISE_INSTALLS_DIR", str(tmp_path))
    stele = tmp_path / "bin" / "stele"
    stele.write_text(STELE)
    stele.chmod(0o755)
    assert (version_mirrors.main([]), capfd.readouterr()) == (
        3,
        (
            "derive bump --git-dir . --check --compat-record :(glob)**/*.snapshot.*\n",
            "",
        ),
    )
