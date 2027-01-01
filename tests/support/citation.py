"""citation's helpers, shared by its tests in both suites (#2706).

tests/unit/test_citation.py, test_citation_check.py and prop_citation.py
and the tests/repo twins import them from here: a helper two suites need
lives in tests/support.
"""

import subprocess
from typing import TYPE_CHECKING

from belt import citation, launcher

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from tests.support import shared as support


DATE = "2026-01-02"
# A workflow that has publish.yml mint a DOI, so a citation belongs in its
# tree (#3886).
WORKFLOW = ".github/workflows/publish.yml"
PUBLISHING = (
    "jobs:\n  r:\n"
    "    uses: monumental-archive/.github/.github/workflows/publish.yml@v1\n"
)
MINT = f"{PUBLISHING}    with:\n      mint-doi: true\n"


class Repo:
    """A planted repository the row stands in."""

    def __init__(
        self, root: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Make `root` a repository, and stand in it."""
        self.root = root
        self.env = env(root / ".home")
        self.git("init", "-q")
        monkeypatch.chdir(root)

    def git(self, *args: str, **extra: str) -> None:
        """Run git in the repository."""
        environ = self.env | extra
        subprocess.run(["git", *args], cwd=self.root, env=environ, check=True)

    def plant(self, files: dict[str, str], *, commit: bool = True) -> None:
        """Write and track the files; commit them on DATE unless told not."""
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "--", *files)
        if commit:
            when = f"{DATE}T12:00:00Z"
            self.git("commit", "-q", "-m", "plant", GIT_COMMITTER_DATE=when)

    def cff(self) -> list[str]:
        """Read the render.

        Returns:
            Its lines.

        """
        return (self.root / "CITATION.cff").read_text().splitlines()


def run(capfd: pytest.CaptureFixture[str]) -> tuple[int, list[str], list[str]]:
    """Run the command.

    Returns:
        Its status, and its stdout and stderr lines.

    """
    status = launcher.ended(lambda: citation.main([]))
    out, err = capfd.readouterr()
    return status, out.splitlines(), err.splitlines()
