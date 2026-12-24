"""The three shell lints' planted trees and texts, shared by their rows (#3098).

`belt embedded-shell`, `belt workflow-shell` and `belt task-shell` are
read by a file of rows each, and their readers by three more: the
workflow and action texts they all plant are written here once, and so
is the tree a row runs a task's own command in.
"""

import shlex
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from belt import launcher, run_values
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support


def workflow(*steps: str) -> str:
    """Wrap step texts (each starting `- `) in a one-job workflow.

    Returns:
        The workflow's text.

    """
    body = "".join(
        "".join(f"      {line}\n" if line else "\n" for line in s.splitlines())
        for s in steps
    )
    return f"on: push\njobs:\n  j:\n    runs-on: x\n    steps:\n{body}"


def step(name: str | None, lines: int) -> str:
    """Build a step whose `run:` block holds `lines` counted lines.

    Returns:
        The step's text at zero indent.

    """
    head = f"- name: {name}\n  run: |\n" if name is not None else "- run: |\n"
    body = "".join(f"    echo {i}\n" for i in range(lines))
    return head + body


def folded(name: str, lines: int, header: str = ">-") -> str:
    """Build a step whose `run:` is a folded block of `lines` lines.

    Returns:
        The step's text at zero indent.

    """
    body = "".join(f"    word{i}\n" for i in range(lines))
    return f"- name: {name}\n  run: {header}\n{body}"


def action(header: str, body: str) -> str:
    """Build a composite action with one bash step under `header`.

    Returns:
        The action's text; the step's body starts on line 8.

    """
    lines = "".join(f"        {x}\n" if x else "\n" for x in body.split("\n"))
    return (
        "name: a\nruns:\n  using: composite\n  steps:\n"
        f"    - name: Act\n      shell: bash\n      run: {header}\n{lines}"
    )


# A workflow the rows plant at a path the action selection reads.
W = ".github/workflows/w.yml"
# How every task file opens (#2189); the ceiling counts neither line.
OPENING = "#!/usr/bin/env bash\nset -euo pipefail\n"
# A workflow that is not UTF-8 is refused by name, once, by each handler
# that reads it: the lint, the ceiling and the rewrite.
NOT_UTF8 = workflow("- run: echo a\n").encode() + b"      - run: echo \xff\n"


class Planted:
    """A tree the row tracks, a task's command run in it as the task runs it (#2706)."""

    def __init__(
        self, root: Path, track: support.Track, as_task: Callable[[str], None]
    ) -> None:
        """Make the row's tree a repository, with nothing tracked yet."""
        self.root = root
        self.track = track
        self.as_task = as_task
        track(root)

    def write(self, rel: str, text: str | bytes, *, tracked: bool = True) -> Path:
        """Write one file, tracked unless asked otherwise.

        Returns:
            Its path.

        """
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        if tracked:
            self.track(self.root)
        return path

    def task(self, name: str) -> int:
        """Run a command as its task's file starts it, under the task's name.

        Returns:
            Its status.

        """
        self.as_task(name)
        line = (MISE / "tasks" / name.replace(":", "/")).read_text().splitlines()[-1]
        words = shlex.split(line)
        command, *argv = words[words.index("-I") + 2 :]
        started = launcher.found(command)
        assert started is not None
        return launcher.ended(lambda: started.main(argv))


def read_runs(text: str) -> list[run_values.Run]:
    """Read a workflow text through the shared reader.

    Returns:
        Its Run records.

    """
    with TemporaryDirectory() as tmp:
        p = Path(tmp) / "w.yml"
        p.write_text(text)
        return list(run_values.runs(p))
