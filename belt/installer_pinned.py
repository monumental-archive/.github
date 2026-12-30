"""lint:installer-pinned: every mise-action step pins mise's own version.

Found the expensive way (v0.18.2 darwin leg): every tool was pinned and
every `uses:` SHA-pinned, but the tool that installs them floated. The
task's file has the history (#117); this is its
logic (#1911).

Each step that runs `jdx/mise-action@` is judged by its own
`with.version`, a `YYYY.N.N` pin, read through the belt's one YAML parser
(belt/workflow_yaml.py): another action's `version` is no pin of mise's
(#3454). A step without one is red, named by its file and line. So is a
tree whose steps pin more than one version, every pin named: the gate
names its tool cache by the mise on the machine, and a step a bump
missed would install another (#3487).

Usage:
  belt installer-pinned

The files are the tracked workflows and action definitions
(belt/selections.py's `actions`): a composite action's install runs in
the calling job, so its mise is the job's (#2970). With none, the
command says it skipped. Exit 0 with one line, 1 with every unpinned
step, and every pin of a tree that holds two versions, named, 2 on a
usage error or a file that cannot be read or parsed, the refusal naming
the file. Stdlib and yq only.
"""

from __future__ import annotations

import argparse
import re
from typing import NamedTuple

from belt import decoded, findings, selections, workflow_command, workflow_yaml
from belt.skipped import skipped

EXIT_RED = 1
EXIT_ERROR = 2
ACTION = "jdx/mise-action@"
PIN = re.compile(r"[0-9]{4}\.[0-9]+\.[0-9]+")


class Step(NamedTuple):
    """One mise-action step: its place, and the version it pins, if any."""

    place: str
    version: str | None


def pin(step: workflow_yaml.Uses) -> str | None:
    """Read the mise version a step's own `with.version` pins.

    Returns:
        The `YYYY.N.N`; None for anything else, or none.

    """
    inputs = step.holder.get("with")
    version = inputs.get("version") if decoded.is_object(inputs) else None
    if isinstance(version, str) and PIN.fullmatch(version):
        return version
    return None


def steps(name: str) -> list[Step]:
    """Read one file's mise-action steps.

    Returns:
        Each, placed as `<file>:<line>`, the step's first line.

    """
    return [
        Step(f"{name}:{step.start}", pin(step))
        for step in workflow_yaml.uses(name)
        if step.reference.startswith(ACTION)
    ]


def judge(found: list[Step]) -> int:
    """Hold a tree's mise-action steps to a pin each, and to one version.

    The steps with no pin are one finding, and every pin where they are
    not all of one version another.

    Returns:
        0 when both hold, EXIT_RED otherwise.

    """
    bad = [step.place for step in found if step.version is None]
    if bad:
        findings.finding(
            "",
            f"mise-action without a mise version pin: {' '.join(bad)}",
            [
                "the installer is a build input — an unpinned mise delivers",
                "same-day releases straight into attested builds (v0.18.2 darwin leg)",
            ],
        )
    pins = [step for step in found if step.version]
    partial = len({step.version for step in pins}) > 1
    if partial:
        findings.finding(
            "",
            "mise pinned at more than one version — a tree installs one:",
            [
                *(f"{step.place}: {step.version}" for step in pins),
                "a partial bump: move every pin to the same version",
            ],
        )
    return EXIT_RED if bad or partial else 0


def main(argv: list[str]) -> int:
    """Judge every tracked workflow and action.

    Returns:
        0 when every step pins the tree's one version, or there is no
        file to judge; EXIT_RED when one does not; argparse's 2 on a
        usage error.

    Raises:
        findings.RefusedError: a file that cannot be read (status
            EXIT_ERROR, naming it).

    """
    parser = argparse.ArgumentParser(
        prog="belt installer-pinned",
        description="Judge every tracked workflow and action",
    )
    parser.parse_args(argv)
    files = selections.selected("actions")
    if not files:
        return skipped("no workflows or actions")
    found: list[Step] = []
    for name in files:
        try:
            found += steps(name)
        except decoded.UndecodableError as err:
            raise findings.RefusedError(
                str(err), subject=name, status=EXIT_ERROR
            ) from err
    status = judge(found)
    if status == 0:
        workflow_command.say("lint:installer-pinned: ok")
    return status
