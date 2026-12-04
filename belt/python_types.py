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
missing is mypy's own refusal (`Cannot find config file`, exit 2).

mypy is run once per environment the code runs in (#2229), each run
resolving imports and the Python version from that environment's
interpreter: a test, a property, a `conftest.py`, a file beside one and
a `testing` package on the pytest tool venv's (pytest and Hypothesis
resolve there), everything else on `python3`, the belt's pin, where a
command runs with nothing installed. The split is read from each file's
path (belt/python_populations.py). A population with no file is not
run; with no pytest installed, every file is on `python3`. The venv is
asserted to sit on the belt's pin (belt/tool_python.py).

Both runs read the same import roots (belt/python_roots.py, #1634):
mypy follows neither a script's own directory nor the sibling root a
file names from its `__file__`, so it is handed both, and the tree the
belt package sits in, where a property file's `from
belt.testing.typed_hypothesis import given` resolves as the properties
runner resolves it (#1604, #2177). Two files that would be one module
are red by name, before mypy is asked.

    belt python-types

The task file skips clean before it when no Python is tracked. Prints
mypy's output on stdout and each refusal as a finding; exits 1 when any
is red.
"""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

from belt import (
    decoded,
    findings,
    python_populations,
    python_roots,
    python_types_seams,
    tool_python,
    tracked,
)
from belt.tree import MISE

# Every tracked Python source and stub, less a vendored tree: the task
# file's guard lists the same, and skips clean when it is empty.
PATHSPECS = (":!vendor/**", "*.py", "*.pyi")


def pinned(belt: Path) -> str:
    """Read the belt's mypy pin.

    Returns:
        The version `pipx:mypy` is pinned at, in the belt's config.toml.

    """
    config = decoded.load_toml((belt / "config.toml").read_bytes())
    tools = decoded.as_object(config.get("tools"), "[tools]")
    return decoded.as_str(tools.get("pipx:mypy"), '[tools] "pipx:mypy"')


def running(mypy: str) -> str:
    """Ask a mypy for its version.

    Returns:
        The version `mypy --version` names, or "" when it names none.

    """
    done = subprocess.run(
        [mypy, "--version"], capture_output=True, text=True, check=False
    )
    words = done.stdout.split() if done.returncode == 0 else []
    return words[1] if len(words) > 1 else ""


def seams(files: list[str]) -> bool:
    """Name every seam in the files, as one finding.

    Returns:
        True when there is one.

    """
    lines = [
        f"{name}:{line}: {reason}"
        for name in files
        for line, reason in python_types_seams.findings(Path(name))
    ]
    if lines:
        findings.finding("", "these lower the org's level for their own file:", lines)
    return bool(lines)


def check(mypy: str, cfg: Path, exe: str, files: list[str], roots: str) -> bool:
    """Run mypy once, on one interpreter, its findings printed.

    Returns:
        True when the run is red.

    """
    done = subprocess.run(
        [mypy, "--config-file", str(cfg), "--python-executable", exe, *files],
        env={**os.environ, "MYPYPATH": roots},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    out = done.stdout.rstrip("\n")
    if out:
        print(out, flush=True)
    red = False
    if f"{cfg}:" in out:
        findings.finding(
            "",
            f"mypy did not load {cfg} cleanly (above) — its defaults would be in force",
        )
        red = True
    if done.returncode != 0:
        findings.finding(
            "",
            f"mypy exited {done.returncode}; findings above, fixed in the"
            " code, never by lowering a level",
        )
        red = True
    return red


def pinned_mypy(belt: Path) -> tuple[str, str] | None:
    """Find mypy on PATH and hold it to the belt's pin.

    Returns:
        mypy's path and version; None with the refusal recorded.

    """
    mypy = shutil.which("mypy")
    if mypy is None:
        findings.finding(
            "",
            "Python tracked but mypy is missing — the belt pins pipx:mypy;"
            " run: mise install",
        )
        return None
    pin, version = pinned(belt), running(mypy)
    if version != pin:
        findings.finding(
            "",
            f"mypy {version or 'unknown'} is running but the belt pins '{pin}'",
            ["reinstall: mise install -f pipx:mypy"],
        )
        return None
    return mypy, version


def interpreters(task: str, files: list[str]) -> list[tuple[str, list[str]]] | None:
    """Split the files by the interpreter each runs on (#2229).

    Returns:
        Each interpreter with its files, `python3`'s first; every file
        on `python3` with no pytest; None with the venv's refusal
        recorded.

    """
    python3 = shutil.which("python3") or "python3"
    if shutil.which("pytest") is None:
        return [(python3, files)]
    venv = tool_python.check(task, "pytest")
    if venv is None:
        return None
    return [
        (python3, python_populations.population(files, "python3")),
        (venv, python_populations.population(files, "venv")),
    ]


def import_roots(files: list[str], belt: Path) -> str | None:
    """Derive MYPYPATH, refusing two files that would be one module.

    Returns:
        The roots joined by `:`; None with the clashes recorded.

    """
    roots, clashes = python_roots.roots(files, str(belt.parent))
    if clashes:
        findings.finding(
            "",
            "these tracked files would be one module,"
            " so an import of that name reaches only one of them:",
            clashes,
        )
        findings.finding(
            "", "rename one of each pair above so every module name is one file's"
        )
        return None
    return ":".join(roots)


def main(argv: list[str]) -> int:
    """Type-check every tracked Python file on its own interpreter.

    Returns:
        0 when every run is clean; 1 when any check is red.

    """
    parser = argparse.ArgumentParser(
        prog="belt python-types",
        description="Type-check the tracked Python with mypy at its strictest",
    )
    parser.parse_args(argv)
    task = findings.task_name()
    files = tracked.tracked(*PATHSPECS)
    belt = Path(os.environ.get("ORG_BELT_DIR") or MISE)
    found = pinned_mypy(belt)
    runs = None if found is None else interpreters(task, files)
    if found is None or runs is None:
        return 1
    mypy, version = found
    red = seams(files)
    roots = import_roots(files, belt)
    if roots is None:
        return 1
    for exe, population in runs:
        if population:
            red = check(mypy, belt / "mypy.ini", exe, population, roots) or red
    if red:
        return 1
    print(f"{task}: {len(files)} file(s) clean under mypy {version}", flush=True)
    return 0
