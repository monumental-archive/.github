"""bestpractices_drift's helpers, shared by both suites (#2706).

tests/unit/test_bestpractices_drift.py and its tests/repo twin import
them from here: a helper two suites need lives in tests/support.
"""

import json
import sys
from typing import TYPE_CHECKING

from belt import bestpractices_drift as drift
from belt import decoded, launcher
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    import pytest

    from tests.support import standins


REPO = "monumental-archive/example"
ID = "14058"
LABEL = f"audit:bestpractices: {REPO} (bestpractices.dev project {ID})"
README = (
    "# example\n\n<!-- badges:begin -->\n"
    f"[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/{ID}/badge)]"
    f"(https://www.bestpractices.dev/projects/{ID})\n"
    "<!-- badges:end -->\n"
)
STEP = (
    "  re-enter the form from the file (docs/best-practices.md); the file is\n"
    "  the source, never edit it to match the site (#1536)\n"
)
FETCHER = """\
import json, os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdout.buffer.write(os.fsencode(os.environ["STUB_OUT"]))
sys.exit(int(os.environ["STUB_RC"]))
"""


def published(
    answers: Mapping[str, object], edit: dict[str, object] | None = None
) -> dict[str, object]:
    """Return the answers as the site serves them, edited.

    Returns:
        The entry: every file key under the site's name, plus the
        fields the site carries that the file does not.

    """
    entry: dict[str, object] = {drift.site_key(k): v for k, v in answers.items()}
    entry |= {"id": int(ID), "name": "example", "badge_percentage_0": 100}
    entry |= {drift.site_key(k): v for k, v in (edit or {}).items()}
    return entry


class Site:
    """A planted repository and the stand-in curl that answers for the site."""

    def __init__(
        self,
        root: Path,
        monkeypatch: pytest.MonkeyPatch,
        track: support.Track,
        answers: Mapping[str, object],
        store: standins.Store,
    ) -> None:
        """Plant the answers and the README; put the stub on PATH."""
        self.root = root / "example"
        self.monkeypatch = monkeypatch
        self.track = track
        self.answers = answers
        bin_dir = root / "bin"
        store.plant(bin_dir / "curl", f"#!{sys.executable}\n{FETCHER}")
        self.log = root / "log"
        self.plant({
            ".bestpractices.json": json.dumps(answers, indent=2) + "\n",
            "README.md": README,
        })
        monkeypatch.setenv("PATH", f"{bin_dir}:{support.environment()['PATH']}")
        monkeypatch.setenv("STUB_LOG", str(self.log))
        monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
        monkeypatch.chdir(self.root)
        self.serve(json.dumps(published(answers)) + "\n200")

    def plant(self, files: dict[str, str]) -> None:
        """Write the files and track the tree."""
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        self.track(self.root)

    def serve(self, out: str, status: int = 0) -> None:
        """Have curl print `out` and exit `status`."""
        self.monkeypatch.setenv("STUB_OUT", out)
        self.monkeypatch.setenv("STUB_RC", str(status))

    def asked(self) -> list[object]:
        """Read every argument list curl was given, in order.

        Returns:
            One list per call.

        """
        if not self.log.exists():
            return []
        lines = self.log.read_bytes().splitlines()
        return [decoded.load_json(line) for line in lines]


def audited(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the leg's command as the launcher ends it.

    Returns:
        Its status, stdout and stderr.

    """
    status = launcher.ended(lambda: drift.main([]))
    out, err = capfd.readouterr()
    return status, out, err
