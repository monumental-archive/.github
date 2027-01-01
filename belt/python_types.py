"""Type-check a repository's tracked Python with mypy at its strictest (#1604).

The body of `lint:python-types`, collected by `ci`. The config is the
belt's (mise/mypy.ini), passed with --config-file, which replaces
discovery: a repository's own mypy config is not read. Two things mypy
itself lets through are red here, each measured on mypy 2.4.1
(docs/tooling-verdicts.md):

- a line mypy prints about the config file: an unknown key or an
  unparsable file is a warning and exit 0 under mypy's defaults;
- a seam in a source file that lowers the org's level for itself
  (inline `# mypy:`, any `# type: ignore`, `no_type_check`), named by
  belt/python_types_seams.py.

A mypy that is not the belt's pin is red by name: a stale install would
check against another version's rules. A delivered config that is
missing is mypy's own refusal (`Cannot find config file`, exit 2), and a
mypy that could not judge ends the command with its status, no later run
started (#3999).

mypy is run once per environment the code runs in (#2229), each run
resolving imports and the Python version from that environment's
interpreter: a test, a property, a `conftest.py`, a file beside one and
a `testing` package on the belt's pytest environment's (pytest and
Hypothesis resolve there), everything else on `python3`, the belt's
pin, where a command runs with nothing installed. The split is read
from each file's path (belt/python_populations.py). A population with
no file is not run, and the pytest environment, built from its lock on
the belt's pin (belt/pytest_env.py), is built only for a file that runs
on it.

Both runs read the same import roots (belt/python_roots.py, #1634):
mypy follows neither a script's own directory nor the sibling root a
file names from its `__file__`, so it is handed both. Two files that
would be one module are red by name, before mypy is asked.

    belt python-types

Skips clean, by name, when no Python is tracked. Prints mypy's output
on stdout and each refusal as a finding; exits 1 when any is red, and
with mypy's own status when it could not judge.
"""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

from belt import (
    decoded,
    findings,
    mise_config,
    pytest_env,
    python_populations,
    python_roots,
    python_types_seams,
    selections,
    tool_run,
    workflow_command,
)
from belt.skipped import skipped
from belt.tree import MISE

# mypy's status for type errors.
REPORTED = 1


def pinned(belt: Path) -> str:
    """Read the belt's mypy pin.

    Returns:
        The version `pipx:mypy` is pinned at.

    """
    pin = mise_config.belt_tools(belt).get("pipx:mypy")
    return decoded.as_str(pin, '[tools] "pipx:mypy"')


def running() -> str | None:
    """Ask the mypy on PATH for its version.

    Returns:
        The version `mypy --version` names; None when it names none.

    Raises:
        findings.RefusedError: what it printed is not UTF-8.

    """
    done = subprocess.run(["mypy", "--version"], capture_output=True)
    if done.returncode != 0:
        return None
    try:
        words = decoded.load_text(done.stdout).split()
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"`mypy --version` printed text that is {err}"
        ) from err
    return words[1] if len(words) > 1 else None


def seams(files: list[str]) -> None:
    """Name every seam in the files, as one finding."""
    lines = [
        f"{name}:{line}: {reason}"
        for name in files
        for line, reason in python_types_seams.findings(Path(name))
    ]
    if lines:
        findings.finding("", "these lower the org's level for their own file:", lines)


def check(cfg: Path, exe: str, files: list[str], roots: str) -> None:
    """Run mypy once, on one interpreter, its output printed, type errors a finding.

    A mypy that could not judge them is `tool_run.unjudged`'s refusal.
    """
    done = subprocess.run(
        ["mypy", "--config-file", str(cfg), "--python-executable", exe, *files],
        env={**os.environ, "MYPYPATH": roots},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    said = decoded.shown_text(done.stdout)
    workflow_command.say_lines(said)
    if f"{cfg}:" in said:
        findings.finding(
            "",
            f"mypy did not load {cfg} cleanly (above) — its defaults would be in force",
        )
    status = tool_run.status(done.returncode)
    if refused := tool_run.unjudged("mypy", status, REPORTED):
        raise refused
    if status != 0:
        findings.finding(
            "",
            f"mypy exited {status}; findings above, fixed in the code, never by"
            " lowering a level",
        )


def pinned_mypy(belt: Path) -> str:
    """Find mypy on PATH and hold it to the belt's pin.

    Returns:
        mypy's version.

    Raises:
        findings.RefusedError: mypy is missing, or not the belt's pin.

    """
    if shutil.which("mypy") is None:
        raise findings.RefusedError(
            "Python tracked but mypy is missing — the belt pins pipx:mypy;"
            " run: MISE_ENV=python mise install",
            mise_config.untracked("python"),
        )
    pin, version = pinned(belt), running()
    if version != pin:
        raise findings.RefusedError(
            f"mypy {version or 'unknown'} is running but the belt pins '{pin}'",
            [
                "reinstall: MISE_ENV=python mise install -f pipx:mypy",
                *mise_config.untracked("python"),
            ],
        )
    return pin


def interpreters(files: list[str]) -> list[tuple[str, list[str]]]:
    """Split the files by the interpreter each runs on (#2229).

    The pytest environment is built only when a file runs on it; one
    that cannot be built refuses through pytest_env.py.

    Returns:
        Each interpreter that has files, with them, `python3`'s first.

    """
    split = python_populations.populations(files)
    runs: list[tuple[str, list[str]]] = []
    if split.python3:
        runs.append(("python3", split.python3))
    if split.venv:
        runs.append((pytest_env.python(), split.venv))
    return runs


def import_roots(files: list[str]) -> str:
    """Derive MYPYPATH, refusing two files that would be one module.

    Returns:
        The roots joined by `:`.

    Raises:
        ExceptionGroup: two refusals, the clashes and their remedy.

    """
    roots, clashes = python_roots.roots(files)
    if clashes:
        raise ExceptionGroup(
            "two tracked files would be one module",
            [
                findings.RefusedError(
                    "these tracked files would be one module,"
                    " so an import of that name reaches only one of them:",
                    clashes,
                ),
                findings.RefusedError(
                    "rename one of each pair above so every module name is one file's"
                ),
            ],
        )
    return ":".join(roots)


def main(argv: list[str]) -> int:
    """Type-check every tracked Python file on its own interpreter.

    Returns:
        0 when every run is clean; 1 when any check is red. A mypy that
        could not judge is `check`'s refusal, with mypy's own status.

    """
    parser = argparse.ArgumentParser(
        prog="belt python-types",
        description="Type-check the tracked Python with mypy at its strictest",
    )
    parser.parse_args(argv)
    task = findings.task_name()
    # Every tracked Python source and stub, less a vendored tree.
    files = selections.files("python")
    if not files:
        return skipped("no Python tracked")
    version = pinned_mypy(MISE)
    runs = interpreters(files)
    before = findings.written()
    seams(files)
    roots = import_roots(files)
    for exe, population in runs:
        check(MISE / "mypy.ini", exe, population, roots)
    if findings.written() > before:
        return 1
    workflow_command.say(f"{task}: {len(files)} file(s) clean under mypy {version}")
    return 0
