"""Find a repository's Python properties and run them (#1332, #2191).

The body of `test:python-properties` (the gate, `gate`) and, in the deep
tests, of `audit:python-properties` (`audit`) and `audit:python-fuzz`
(`fuzz`), one command so the three tasks find the same files the same way.

The subject is every tracked `prop_*.py` outside vendor/. Those files
sit beside the `test_*.py` suites they extend and are pytest tests
using `@given` (#2177); a repository's own `test` task never collects
them, so its ordinary suites run without Hypothesis. The gate half
also holds that line: a tracked Python file that is not a property
file and imports Hypothesis (belt/hypothesis_imports.py) is red by
name. The belt's runner's plugin is the one other file that may. A
property takes Hypothesis's own `given`: the belt's mypy reads the
test package without the two flags that refused it (#2706,
mise/mypy.ini).

THE INTERPRETER IS THE BELT'S PYTEST ENVIRONMENT'S, built from its
lock on the belt's pin, Hypothesis in it (belt/pytest_env.py, #2498).
The properties import the repository's own helpers, which the gate's
`test` runs on `python3`; an environment on an interpreter of its own
would test them on a different Python, silently. The runner,
belt/testing/property_runner.py, imports pytest and Hypothesis, which
this interpreter does not have: it is started on the environment's,
with the files, and its status is this command's. The search by
coverage (#3671) is the runner's too. ORG_SHARD=k/n reaches it in the
environment (#1631, #2160), beside git's variables naming no repository
(belt/no_repository.py, #3943).

    belt python-properties gate|audit|fuzz

Skips clean, by name, when no tracked file is named `prop_*.py`.
Exits 1 with a refusal, else the runner's status.
"""

import argparse
import os
import subprocess
from pathlib import PurePosixPath

from belt import findings, hypothesis_imports, pytest_env, selections, tracked
from belt.no_repository import NO_REPOSITORY
from belt.skipped import Skip, skipped
from belt.tree import ROOT

LABELS = {
    "gate": "test:python-properties",
    "audit": "audit:python-properties",
    "fuzz": "audit:python-fuzz",
}
# git's default pathspec lets `*` cross a slash, so this lists every
# `*prop_*.py` at any depth; `property_files` keeps the ones whose NAME
# starts prop_.
PROPERTIES = (":!vendor/**", "*prop_*.py")
# The belt's own file that imports Hypothesis and is no property file:
# the runner's plugin.
EXEMPT = frozenset({"belt/testing/property_profiles.py"})
RUNNER = "property-runner"
REMEDY = (
    "property tests live in prop_*.py, so the ordinary suites run with"
    " nothing installed"
)


def is_property(path: str) -> bool:
    """Say whether a path names a property file.

    Returns:
        True when its name is `prop_*.py`.

    """
    return PurePosixPath(path).match("prop_*.py")


def leaks() -> list[str]:
    """Name the tracked Python files that import Hypothesis and may not.

    Returns:
        Each importer that is neither a property file nor exempt, and
        each such file that cannot be read, with its reason.

    """
    ordinary = [
        f
        for f in selections.files("python")
        if f.endswith(".py") and not is_property(f) and f not in EXEMPT
    ]
    return hypothesis_imports.importers(ordinary)


def property_files() -> list[str] | Skip:
    """List the tracked property files: the command's first step.

    Returns:
        Every tracked `prop_*.py` outside vendor/, or the skip where none is.

    """
    files = [f for f in tracked.files(*PROPERTIES) if is_property(f)]
    return files or Skip("no prop_*.py tracked")


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    profile: str


def main(argv: list[str]) -> int:
    """Find the property files, hold the line, and run them on the venv.

    Returns:
        0 when skipped or every property held; the runner's status.

    Raises:
        findings.RefusedError: a file that is not a property file
            imports Hypothesis, each named.

    """
    parser = argparse.ArgumentParser(
        prog="belt python-properties", description="Run the property files"
    )
    parser.add_argument("profile", choices=LABELS)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    label = LABELS[args.profile]
    # The task this reports for, where mise named none (#1934); the
    # runner inherits it.
    os.environ.setdefault("MISE_TASK_NAME", label)
    files = property_files()
    if isinstance(files, Skip):
        return skipped(files.why)
    if args.profile == "gate":
        leaked = leaks()
        if leaked:
            raise findings.RefusedError(
                "these import Hypothesis (or cannot be read) but are not"
                " prop_*.py files:",
                [*leaked, REMEDY],
            )
    venv = pytest_env.python()
    runner = [venv, "-I", str(ROOT), RUNNER, args.profile, *files]
    return subprocess.run(runner, env=os.environ | NO_REPOSITORY).returncode
