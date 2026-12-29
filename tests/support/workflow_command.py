"""workflow_command's helpers, shared by both suites (#2706).

tests/unit/test_workflow_command.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

import ast
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

# Any workflow command: `::` and a command name, then `::` or the space
# before properties. A name not yet used is refused without a list.
COMMAND = re.compile(r"::[A-Za-z][A-Za-z0-9_-]*(::| )")


def command_strings(source: str) -> list[int]:
    """Find the lines holding a string that begins a workflow command.

    Returns:
        The line of each plain literal, or f-string whose literal head,
        that begins a workflow command.

    """
    tree = ast.parse(source)
    # An f-string's literal pieces are read through the f-string: only
    # its head begins the printed text.
    inner = {
        id(part)
        for node in ast.walk(tree)
        if isinstance(node, ast.JoinedStr)
        for part in node.values
    }
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and id(node) not in inner:
            if isinstance(node.value, str) and COMMAND.match(node.value):
                lines.add(node.lineno)
        elif isinstance(node, ast.JoinedStr) and node.values:
            first = node.values[0]
            if (
                isinstance(first, ast.Constant)
                and isinstance(first.value, str)
                and COMMAND.match(first.value)
            ):
                lines.add(node.lineno)
    return sorted(lines)


def read_back(text: str) -> list[tuple[str, str]]:
    """Read a file of outputs or variables back, as the runner does (#3708).

    Modelled on `EnvFileKeyValuePairs` (actions/runner v2.338.2,
    src/Runner.Worker/FileCommandManager.cs): whichever of `=` and `<<`
    comes first in a line says its form.

    Returns:
        Each name and its value, in the file's order: of a name given
        twice, the runner keeps the last.

    """
    pairs: list[tuple[str, str]] = []
    lines = iter(text.removesuffix("\n").split("\n") if text else [])
    for line in lines:
        name, form, rest = min(
            (line.partition(form) for form in ("=", "<<")), key=lambda cut: len(cut[0])
        )
        assert form, f"neither name=value nor name<<delimiter: {line!r}"
        pairs.append((
            name,
            rest if form == "=" else "\n".join(iter(lambda: next(lines), rest)),
        ))
    return pairs


@dataclass(frozen=True)
class Runner:
    """The files a job's runner names for a step's outputs and variables."""

    outputs_file: Path
    variables_file: Path

    def outputs(self) -> str:
        """Take what was written as step outputs since the last call.

        Returns:
            The text; none where nothing was written.

        """
        return taken(self.outputs_file)

    def variables(self) -> str:
        """Take what was written as job variables since the last call.

        Returns:
            The text; none where nothing was written.

        """
        return taken(self.variables_file)


def runner_in(directory: Path, monkeypatch: pytest.MonkeyPatch) -> Runner:
    """Name the files a step's outputs and a job's variables go to.

    Returns:
        Both files, empty, in `directory`.

    """
    named = Runner(directory / "outputs", directory / "variables")
    monkeypatch.setenv("GITHUB_OUTPUT", str(named.outputs_file))
    monkeypatch.setenv("GITHUB_ENV", str(named.variables_file))
    named.outputs_file.write_text("")
    named.variables_file.write_text("")
    return named


def taken(file: Path) -> str:
    """Read a file and empty it.

    Returns:
        What it held.

    """
    text = file.read_text()
    file.write_text("")
    return text
