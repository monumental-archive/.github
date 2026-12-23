"""python_types' helper, shared by both suites (#2706, #2803).

tests/unit/test_python_types.py runs the command with a stand-in mypy,
and its tests/repo twin with the belt's own: each from a planted tree,
through `run`.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt import launcher, python_types

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from tests.support import shared as support

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:python-types"
# What the seam guard says of every type-ignore comment, coded or bare.
IGNORED = "`# type: ignore` hides a finding; type the code instead"


@dataclass(frozen=True)
class Run:
    """What one run of the command left."""

    status: int
    out: str
    err: str


def run(
    tree: Path,
    files: dict[str, str],
    *,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Run:
    """Plant and track `files` in `tree`, and run the command from it.

    The command is ended as the launcher ends it, so a refusal is
    written and its status is the one production gives.

    Returns:
        The status and both streams.

    """
    for name, text in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    track(tree)
    monkeypatch.chdir(tree)
    status = launcher.ended(lambda: python_types.main([]))
    return Run(status, *capfd.readouterr())
