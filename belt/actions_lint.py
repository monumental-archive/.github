r"""lint:actions: actionlint on the tracked workflows, the canon's tree followed.

The task's comment in mise/config.toml has the reasons; this is the
command its file starts (#2007, #2706).

actionlint runs on exactly the tracked workflows (belt/selections.py's
`workflows`), handed through belt/tool_run.py, never on the directory,
which it would walk, untracked files and all; with none, the command
says it skipped. Two `-ignore` flags hold the
documented exceptions: GitHub's `$/` self-repository syntax and the
ubuntu-26.04 runner labels, both newer than actionlint 1.7.12, each
anchored so any other malformed `uses:` or unknown label stays red.

shellcheck, which actionlint runs on every `run:` block, is told where
`.org-canon` is (#1715): a directory of this run's own holds
`.org-canon` as a link to the canon tree the package sits in
(belt/tree.py's `ROOT`) and goes when the run ends, so nothing is
written in the working tree.

Usage:
  belt actions-lint

Exit 0 when actionlint passes; 1 with one refusal naming the fix when it
does not (its own report is above it); 2 on a usage error or no
actionlint on PATH. Stdlib only.
"""

from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

from belt import findings, selections, tool_run
from belt.skipped import skipped
from belt.tree import ROOT

EXIT_ERROR = 2
# GitHub's `$/` self-repository syntax (#165), anchored to its prefix.
SELF_REF = 'specifying action "\\$/'
# The ubuntu-26.04 runner labels, x64 and arm, and no other.
RUNNER = 'label "ubuntu-26\\.04(-arm)?" is unknown'


def main(argv: list[str]) -> int:
    """Run actionlint on the tracked workflows.

    Returns:
        0 when it passes, or there is no workflow; argparse's 2 on a
        usage error.

    Raises:
        findings.RefusedError: actionlint reported (its report above),
            or is not on PATH (status EXIT_ERROR).

    """
    parser = argparse.ArgumentParser(
        prog="belt actions-lint", description="Run actionlint on the tracked workflows"
    )
    parser.parse_args(argv)
    workflows = selections.selected("workflows")
    if not workflows:
        return skipped("no workflows")
    with tempfile.TemporaryDirectory() as src:
        (Path(src) / ".org-canon").symlink_to(ROOT)
        opts = f"{os.environ.get('SHELLCHECK_OPTS', '')} --source-path={src}"
        command = ["actionlint", "-color", "-ignore", SELF_REF, "-ignore", RUNNER]
        try:
            red = tool_run.over(
                command, workflows, os.environ | {"SHELLCHECK_OPTS": opts}
            )
        except FileNotFoundError:
            raise findings.RefusedError(
                "actionlint is not on PATH", status=EXIT_ERROR
            ) from None
    if red:
        raise findings.RefusedError(
            "actionlint findings above — fixed by hand; fix:actions only re-pins"
            " uses: (pinact)"
        )
    return 0
