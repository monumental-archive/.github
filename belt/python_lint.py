"""lint:python: ruff's lint and format check over the Python and ruff's configs.

The task's comment in mise/config.toml has the rule; this is its body
(#2706). Reads the Python and ruff's configuration files
(belt/selections.py) and hands them to ruff at the delivered config,
`mise/ruff.toml` in the package's own tree, in two checks: `ruff
check`, and `ruff format --check`. A configuration file is an input
because ruff has rules for its own configuration, and they see only a
file they are handed: a selector ruff has renamed (`renamed-rule`) or
one written as a code (`rule-codes-in-selectors`) is red (#2851).
Neither check needs the other's result, so both run and the command is
red once (#2500). No Python and no ruff config tracked is the task's
skip.

Usage:
  belt python-lint

Exit 0 when both are clean; otherwise each red check's report, in
ruff's words, then its refusal naming fix:python, status 1.
"""

import argparse

from belt import findings, selections, tool_run
from belt.skipped import skipped
from belt.tree import MISE


def main(argv: list[str]) -> int:
    """Lint the tracked Python and ruff configs, and check their format.

    Returns:
        0 on a skip or a pass; argparse's 2 on a usage error.

    Raises:
        ExceptionGroup: a `findings.RefusedError` for each red check, in
            the order run.

    """
    argparse.ArgumentParser(
        prog="belt python-lint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = selections.selected("python") + selections.selected("ruff-configs")
    if not files:
        return skipped("no Python or ruff config tracked")
    config = str(MISE / "ruff.toml")
    refused: list[findings.RefusedError] = []
    if tool_run.over(["ruff", "check", "--config", config], files) != 0:
        refused.append(
            findings.RefusedError(
                "findings above — run fix:python for ruff's safe fixes;"
                " the rest by hand"
            )
        )
    if tool_run.over(["ruff", "format", "--config", config, "--check"], files) != 0:
        refused.append(
            findings.RefusedError("formatting differs from the org's — run fix:python")
        )
    if refused:
        raise ExceptionGroup("lint:python is red", refused)
    return 0
