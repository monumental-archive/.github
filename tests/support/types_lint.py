"""types_lint's helpers, shared by both suites (#2706).

tests/unit/test_types_lint.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

from typing import TYPE_CHECKING

from belt import types_lint

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

    from tests.support import shared as support


TASK = "lint:types"
SOURCE = "export const a = 1;\n"
MODULE = '{"name": "fixture", "private": true, "type": "module"}\n'
NOCHECK_REMEDY = (
    "  use @ts-expect-error with a written reason on the single line that needs it"
)
BARE_REMEDY = (
    "  the compiler retires the directive when the error goes; it cannot supply the why"
)


class Planter:
    """Plant a row's files as a tracked tree and stand in it, as the task does."""

    def __init__(
        self,
        tree: Path,
        monkeypatch: pytest.MonkeyPatch,
        as_task: Callable[[str], None],
        track: support.Track,
    ) -> None:
        """Hold the row's tree and the fixtures that stand it in."""
        self.tree = tree
        self.monkeypatch = monkeypatch
        self.as_task = as_task
        self.track = track

    def __call__(self, files: dict[str, str]) -> Path:
        """Plant and track `files`, make node_modules and step in.

        Returns:
            The tree.

        """
        self.as_task(TASK)
        for name, text in files.items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text)
        self.track(self.tree)
        (self.tree / "node_modules").mkdir()
        self.monkeypatch.chdir(self.tree)
        return self.tree


def command() -> int:
    """Run the command as the task file does.

    Returns:
        Its status.

    """
    return types_lint.main([])
