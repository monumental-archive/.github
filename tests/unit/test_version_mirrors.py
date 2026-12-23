"""lint:version-mirrors' one start of stele, belt/version_mirrors.py (#2706).

The skip, the refusal with no stele, the belt's real stele and the
usage error are the rows tests/unit/test_stele_commands.py shares with
release:preview. These hold what is this command's alone: the words
stele is started with, and what `--help` says.
"""

from typing import TYPE_CHECKING

import pytest

from belt import version_mirrors
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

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
    stele = tmp_path / "bin" / "stele"
    stele.write_text(STELE)
    stele.chmod(0o755)
    assert (version_mirrors.main([]), capfd.readouterr()) == (
        3,
        ("derive bump --git-dir . --check\n", ""),
    )


def test_help_says_what_the_command_checks(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--help`: the usage, and the module's first line."""
    monkeypatch.setenv("COLUMNS", "100")
    with pytest.raises(SystemExit) as ended:
        version_mirrors.main(["--help"])
    assert (ended.value.code, capfd.readouterr()) == (
        0,
        (
            (
                "usage: belt version-mirrors [-h]\n"
                "\n"
                "lint:version-mirrors: every version mirror carries the released"
                " version.\n"
                "\n"
                "options:\n"
                "  -h, --help  show this help message and exit\n"
            ),
            "",
        ),
    )
