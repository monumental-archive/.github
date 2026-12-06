"""Find a repository's Python properties and run them (#1332, #2191).

The body of `test:python-properties` (the gate, `gate`) and
`audit:python-properties` (the Monday audit, `audit`), one command so
the two tasks find the same files the same way.

The subject is every tracked `prop_*.py` outside vendor/. Those files
sit beside the `test_*.py` suites they extend and are pytest tests
using `@given` (#2177); a repository's own `test` task never collects
them, so its ordinary suites run without Hypothesis. The gate half
also holds that line: a tracked Python file that is not a property
file and imports Hypothesis (belt/hypothesis_imports.py) is red by
name. The belt's runner and its typed `given` are the two other files
that may. That a property takes the belt's typed `given`, not
Hypothesis's own, is `lint:python-types`'s: the belt's mypy reds
Hypothesis's `given` on every property it decorates (#1604).

THE INTERPRETER IS THE PYTEST TOOL VENV'S, asserted to be the belt's
pin and to import Hypothesis (belt/tool_python.py, #1788). The
properties import the repository's own helpers, which the gate's
`test` runs on `python3`; a venv uv built on an interpreter of its own
would test them on a different Python, silently. The runner,
belt/testing/property_runner.py, imports pytest and Hypothesis, which
this interpreter does not have: it is started on the venv's, with the
files, and its status is this command's. ORG_SHARD=k/n reaches it in
the environment (#1631, #2160).

    belt python-properties gate|audit

The task file skips clean before it when no `*prop_*.py` is tracked;
this skips clean, by name, when none of those is named `prop_*.py`.
Exits 1 with a refusal, else the runner's status.
"""

import argparse
import os
import subprocess
from pathlib import PurePosixPath

from belt import findings, hypothesis_imports, selections, tool_python, tracked
from belt.tree import PACKAGE

LABELS = {"gate": "test:python-properties", "audit": "audit:python-properties"}
# git's default pathspec lets `*` cross a slash, so this lists every
# `*prop_*.py` at any depth; `properties` keeps the ones whose NAME
# starts prop_.
PROPERTIES = (":!vendor/**", "*prop_*.py")
# The belt's own files that import Hypothesis and are no property file:
# the runner's plugin and the typed `given`.
EXEMPT = frozenset({
    "belt/testing/property_profiles.py",
    "belt/testing/typed_hypothesis.py",
})
# The launcher the runner is started through, on the venv's interpreter:
# the package's own directory (belt/tree.py).
BELT = PACKAGE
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
        for f in selections.selected("python")
        if f.endswith(".py") and not is_property(f) and f not in EXEMPT
    ]
    return hypothesis_imports.importers(ordinary)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    profile: str


def main(argv: list[str]) -> int:
    """Find the property files, hold the line, and run them on the venv.

    Returns:
        0 when skipped or every property held; 1 with a refusal or a
        failed run.

    """
    parser = argparse.ArgumentParser(
        prog="belt python-properties", description="Run the property files"
    )
    parser.add_argument("profile", choices=("gate", "audit"))
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    label = LABELS[args.profile]
    # The task this reports for, where mise named none (#1934); the
    # runner inherits it.
    os.environ.setdefault("MISE_TASK_NAME", label)
    files = [f for f in tracked.tracked(*PROPERTIES) if is_property(f)]
    if not files:
        print(f"{label}: no prop_*.py tracked, skipped")
        return 0
    if args.profile == "gate":
        leaked = leaks()
        if leaked:
            findings.finding(
                "",
                "these import Hypothesis (or cannot be read) but are not"
                " prop_*.py files:",
                [*leaked, REMEDY],
            )
            return 1
    venv = tool_python.check(label, "pytest")
    if venv is None or tool_python.check(label, "pytest", "hypothesis") is None:
        return 1
    runner = [venv, "-I", str(BELT), RUNNER, args.profile, *files]
    return subprocess.run(runner).returncode
