"""lint:python: ruff's lint and format check over the Python and ruff's configs.

The task's file has the rule; this is its body
(#2706). Reads the Python and ruff's configuration files
(belt/selections.py) and hands them to ruff at the delivered config,
`mise/ruff.toml` in the package's own tree, in two checks: `ruff
check`, and `ruff format --check`. A configuration file is an input
because ruff has rules for its own configuration, and they see only a
file they are handed: a selector ruff has renamed (`renamed-rule`) or
one written as a code (`rule-codes-in-selectors`) is red (#2851).
Neither check needs the other's result, so both run and the command is
red once (#2500).

It applies where the repository has Python or configures ruff: a
`pyproject.toml` with no `[tool.ruff]` table is another tool's file and
does not count alone (#3638). `inputs` says so, for fix:python too.
Anywhere else is the task's skip.

Usage:
  belt python-lint

Exit 0 when both are clean; otherwise each red check's report, in
ruff's words, then its refusal: one naming fix:python, status 1, for a
check that reported findings, and ruff's own status for one that could
not judge, a config it cannot read among the causes (#3999).
"""

import argparse
from pathlib import Path

from belt import decoded, findings, selections, tool_run
from belt.skipped import Skip, skipped
from belt.tree import MISE

# ruff's status for findings, and for a file it would reformat.
REPORTED = 1


def has_ruff_table(pyproject: Path) -> bool:
    """Say whether a `pyproject.toml` configures ruff.

    One that is not TOML is `decoded.toml_file`'s refusal.

    Returns:
        True when it holds a `[tool.ruff]` table, an empty one included.

    """
    tool = decoded.toml_file(pyproject).get("tool")
    return decoded.is_object(tool) and decoded.is_object(tool.get("ruff"))


def inputs() -> list[str] | Skip:
    """List the files ruff is handed: both commands' first step.

    A `pyproject.toml` is read only where nothing else tracked settles
    that ruff applies; everywhere else what it holds is ruff's to judge.

    Returns:
        The tracked Python, then every file of `ruff-configs`; the skip
        where there is no Python and none of those files configures ruff.

    """
    python = selections.files("python")
    configs = selections.files("ruff-configs")
    if (
        python
        or any(Path(config).name != "pyproject.toml" for config in configs)
        or any(has_ruff_table(Path(config)) for config in configs)
    ):
        return python + configs
    return Skip("no Python or ruff config tracked")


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
    files = inputs()
    if isinstance(files, Skip):
        return skipped(files.why)
    config = str(MISE / "ruff.toml")
    refused: list[findings.RefusedError] = []
    for check, options, found in (
        (
            "check",
            [],
            "findings above — run fix:python for ruff's safe fixes; the rest by hand",
        ),
        (
            "format",
            ["--check"],
            "formatting differs from the org's — run fix:python",
        ),
    ):
        status = tool_run.over(["ruff", check, "--config", config, *options], files)
        if status != 0:
            refused.append(
                tool_run.unjudged(f"ruff {check}", status, REPORTED)
                or findings.RefusedError(found)
            )
    if refused:
        raise ExceptionGroup("lint:python is red", refused)
    return 0
