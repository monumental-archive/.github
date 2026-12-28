"""lint:installer-pinned: every mise-action step pins mise's own version.

Found the expensive way (v0.18.2 darwin leg): every tool was pinned and
every `uses:` SHA-pinned, but the tool that installs them floated. The
task's comment in mise/config.toml has the history (#117); this is its
logic (#1911).

Each step that runs `jdx/mise-action@` is judged by its own
`with.version`, a `YYYY.N.N` pin, read through the belt's one YAML parser
(belt/workflow_yaml.py): another action's `version` is no pin of mise's
(#3454). A step without one is red, named by its file and line.

Usage:
  belt installer-pinned

The files are the tracked workflows and action definitions
(belt/selections.py's `actions`): a composite action's install runs in
the calling job, so its mise is the job's (#2970). With none, the
command says it skipped. Exit 0 with one line, 1 with every unpinned
step named, 2 on a usage error or a file that cannot be read or parsed,
the refusal naming the file. Stdlib and yq only.
"""

from __future__ import annotations

import argparse
import re

from belt import decoded, findings, selections, workflow_yaml
from belt.skipped import skipped

EXIT_ERROR = 2
ACTION = "jdx/mise-action@"
PIN = re.compile(r"[0-9]{4}\.[0-9]+\.[0-9]+")


def pinned(step: workflow_yaml.Uses) -> bool:
    """Say whether a step's own `with.version` is a mise version.

    Returns:
        True for a `YYYY.N.N`; False for anything else, or none.

    """
    inputs = step.holder.get("with")
    version = inputs.get("version") if decoded.is_object(inputs) else None
    return isinstance(version, str) and PIN.fullmatch(version) is not None


def unpinned(name: str) -> list[str]:
    """Name one file's mise-action steps that pin no mise version.

    Returns:
        Each as `<file>:<line>`, the step's first line.

    """
    return [
        f"{name}:{step.start}"
        for step in workflow_yaml.uses(name)
        if step.reference.startswith(ACTION) and not pinned(step)
    ]


def main(argv: list[str]) -> int:
    """Judge every tracked workflow and action.

    Returns:
        0 when every step is pinned, or there is no file to judge;
        argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: a file that cannot be read (status
            EXIT_ERROR, naming it), or steps with no pin, each named
            by its file and line.

    """
    parser = argparse.ArgumentParser(
        prog="belt installer-pinned",
        description="Judge every tracked workflow and action",
    )
    parser.parse_args(argv)
    files = selections.selected("actions")
    if not files:
        return skipped("no workflows or actions")
    bad: list[str] = []
    for name in files:
        try:
            bad += unpinned(name)
        except decoded.UndecodableError as err:
            raise findings.RefusedError(
                str(err), subject=name, status=EXIT_ERROR
            ) from err
    if bad:
        raise findings.RefusedError(
            f"mise-action without a mise version pin: {' '.join(bad)}",
            [
                "the installer is a build input — an unpinned mise delivers",
                "same-day releases straight into attested builds (v0.18.2 darwin leg)",
            ],
        )
    print("lint:installer-pinned: ok")
    return 0
