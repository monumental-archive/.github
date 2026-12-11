"""The Python mutation gate's planted history, shared by both suites (#2698).

tests/unit/test_mutants_python.py runs the gate with mutmut stood in,
and its tests/repo twin with the real one; both plant a base on
origin/main and a head on top of it, and name the event a run is.
"""

import json
import subprocess
from typing import TYPE_CHECKING

from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

ADD_TESTS = """from pkg import add


def test_add() -> None:
    assert add.add(2, 3) == 5
"""
# pkg.add's one mutant, which ADD_TESTS kills, and pkg.sub's, which a
# head that adds pkg/sub.py brings.
HELD = "pkg.add.x_add__mutmut_1"
ADDED = "pkg.sub.x_sub__mutmut_1"


def git(root: Path, *args: str) -> str:
    """Run git in the planted repository.

    Returns:
        Its output, stripped.

    """
    return subprocess.run(
        ["git", "-C", str(root), *args],
        env=support.environment(),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def committed(root: Path, subject: str) -> str:
    """Commit everything in the planted repository.

    Returns:
        The commit's id.

    """
    git(root, "add", "-A")
    git(root, "-c", "commit.gpgsign=false", "commit", "-q", "-m", subject)
    return git(root, "rev-parse", "HEAD")


def history(root: Path, track: support.Track, head: dict[str, str]) -> tuple[str, str]:
    """Plant a base, pkg.add, on origin/main, and a head that adds files.

    Returns:
        The base's and the head's commits.

    """
    support.package_tree(root, "add", support.ADD, ADD_TESTS, track=track)
    base = committed(root, "base")
    git(root, "update-ref", "refs/remotes/origin/main", base)
    for path, text in head.items():
        (root / path).write_text(text)
    return base, committed(root, "head")


def evented(
    monkeypatch: pytest.MonkeyPatch, where: Path, name: str, event: dict[str, object]
) -> Path:
    """Name the event the run is, and write its file, as the runner does.

    Returns:
        The event file.

    """
    path = where / "event.json"
    path.write_text(json.dumps(event))
    monkeypatch.setenv("GITHUB_EVENT_NAME", name)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    return path
