"""Where a command that reads a tool's report into findings runs (#1935, #1955).

The rows of `belt arbitre-findings`, `belt lychee-findings` and `belt
stele-findings` stand a stub of the tool on PATH and a findings file of their
own, as the task that runs the command does, and read back the records it
appended. `records` reads any findings file, the writers' own rows' too.
"""

import os
from typing import TYPE_CHECKING

from belt import decoded

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from tests.support import shared as support
    from tests.support.stub_tool import StubTool


def records(file: Path) -> list[dict[str, object]]:
    """Read every record appended to a findings file.

    Returns:
        The records, in order; none when the file was not written.

    """
    if not file.exists():
        return []
    return [
        decoded.as_object(decoded.load_json(line), "a record")
        for line in file.read_bytes().splitlines()
    ]


class Adapter:
    """A command over a stub tool, run as `task` in a directory of the row's."""

    def __init__(
        self, tmp_path: Path, task: str, *, env: support.Env, tool: StubTool
    ) -> None:
        """Name the task, the tool, the findings file and where the command stands."""
        self.task = task
        self.make_env = env
        self.tool = tool
        self.dir = tmp_path
        self.tree = tmp_path
        self.file = tmp_path / "findings" / "job.jsonl"

    def enter(self, monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
        """Stand in the tree as a task runs the command, under `env`."""
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)

    def answer(
        self,
        monkeypatch: pytest.MonkeyPatch,
        document: str,
        status: int,
        path: str | None = None,
    ) -> None:
        """Have the stub answer `document` and `status` when the command runs."""
        env = self.make_env(
            PATH=path or f"{self.tool.bin}{os.pathsep}{os.environ['PATH']}",
            ORG_FINDINGS=str(self.file),
            MISE_TASK_NAME=self.task,
            **self.tool.answer(document, status),
        )
        self.enter(monkeypatch, env)
