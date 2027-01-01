"""A tracked tree of workflows, and a lint command's verdict on it.

The rows of `lint:capability-boundary` and `lint:installer-pinned` plant
each workflow by its text, then run the command over what git tracks.
"""

from typing import TYPE_CHECKING

from belt import launcher

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

    from tests.support import shared as support


class WorkflowTree:
    """A tree of workflows, judged by the command whose `main` it is given."""

    def __init__(
        self, tree: Path, track: support.Track, main: Callable[[list[str]], int]
    ) -> None:
        """Make an empty workflows directory."""
        self.tree = tree
        self.track = track
        self.main = main
        (self.tree / ".github" / "workflows").mkdir(parents=True)

    def plant(self, name: str, text: str | bytes) -> str:
        """Write one workflow, untracked until `run`.

        Returns:
            Its path from the tree's top.

        """
        rel = f".github/workflows/{name}"
        path = self.tree / rel
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        return rel

    def run(self, capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
        """Track the tree, and run the command in it as the launcher ends it.

        Returns:
            The status, stdout and stderr.

        """
        self.track(self.tree)
        status = launcher.ended(lambda: self.main([]))
        out, err = capfd.readouterr()
        return status, out, err
