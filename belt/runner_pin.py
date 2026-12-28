r"""lint:runner-pin: every runs-on is a named pin, and no label floats.

Found by the #290 audit: a floating runner label (`ubuntu-latest`)
migrates on GitHub's schedule with no diff, no pull request and no
Renovate roll. The task's comment in mise/config.toml has the history;
this is its logic (#1911). Each file is read through the belt's one YAML parser
(belt/workflow_yaml.py), so a rule broken in another spelling is broken
still (#3454). Two checks per file:

  every label a job's `runs-on` names, written as a string, a list or a
  `group` and `labels`, is a `${{ … matrix. … }}` indirection or a
  pinned literal, name-version optionally suffixed (ubuntu-24.04,
  ubuntu-24.04-arm, macos-15-intel); a `runs-on` that names no label
  pins no image;
  no scalar, a key or a value, holds `ubuntu-latest`, `macos-latest` or
  `windows-latest`, which closes the matrix laundering hole: a floating
  value reaching runs-on through a matrix include or a bash case arm.
  A script's comment lines are left out: a comment reaches no runs-on.

Every offender is named in one finding, in the order the files are
given (workflows, then templates): a file's unpinned labels, then its
first floating label, by the line that holds it (`run_values.place`).

Usage:
  belt runner-pin

checks the tracked workflows and templates (belt/selections.py), and
with neither says it skipped. Exit 0 with one summary line, 1 with every
offender named, 2 on a usage error or a file that cannot be read or
parsed. Stdlib and yq only.
"""

from __future__ import annotations

import argparse
import re

from belt import decoded, findings, run_values, selections, workflow_yaml
from belt.skipped import skipped

EXIT_RED = 1
EXIT_ERROR = 2
PINNED = re.compile(r"[a-z]+-[0-9][a-z0-9.-]*")
FLOAT = re.compile(r"(ubuntu|macos|windows)-latest")
# The path of a step's `run` value.
SCRIPT = re.compile(r"jobs/[^/]+/steps/[0-9]+/run")
TAIL = [
    "pin every runs-on to a named image version (ubuntu-24.04, not",
    "ubuntu-latest) — Renovate rolls named pins as visible diffs;",
    "a floating label migrates with no diff at all (#290).",
]


def indirect(value: str) -> bool:
    r"""Say whether a runs-on value is a matrix indirection.

    Returns:
        True for `${{`, then `matrix.` somewhere, then `}}` at the end:
        the shell's case pattern `\$\{\{*matrix.*\}\}`.

    """
    head, tail = "${{", "}}"
    if not (value.startswith(head) and value.endswith(tail)):
        return False
    return "matrix." in value[len(head) : -len(tail)]


def unpinned(named: workflow_yaml.RunsOn) -> list[str]:
    """Name what a `runs-on` leaves unpinned.

    Returns:
        Each label that is no pin and no matrix indirection; where it
        names no label, that it names none.

    """
    if not named.labels:
        return ["a group with no labels" if named.group else ""]
    return [
        label
        for label in named.labels
        if not indirect(label) and not PINNED.fullmatch(label)
    ]


def floating(scalar: workflow_yaml.Scalar) -> str | None:
    """Find the first floating label a scalar holds.

    Returns:
        `<line>:<text>`, the file's line and the scalar's own line of
        text, or None.

    """
    script = SCRIPT.fullmatch(scalar.path)
    for offset, line in enumerate(scalar.text.split("\n")):
        if script and line.lstrip().startswith("#"):
            continue
        if FLOAT.search(line):
            return f"{run_values.place(scalar, offset)}:{line}"
    return None


def offences(name: str) -> list[str]:
    """Name one file's unpinned runs-on labels and its first floating label.

    Returns:
        Each offence as the message carries it.

    """
    jobs = workflow_yaml.jobs(workflow_yaml.document(name)).values()
    runners = [named for job in jobs if (named := workflow_yaml.runs_on(job))]
    found = [
        f"{name}(runs-on: {label})" for named in runners for label in unpinned(named)
    ]
    floats = (floating(scalar) for scalar in workflow_yaml.scalars(name))
    first = next(filter(None, floats), None)
    if first:
        found.append(f"{name}(floating label: {first})")
    return found


def main(argv: list[str]) -> int:
    """Check every runs-on in the tracked workflows and templates.

    Returns:
        0 when every label is pinned, or there is no workflow or
        template; EXIT_RED with every offender named.

    Raises:
        findings.RefusedError: a file cannot be read or parsed.

    """
    parser = argparse.ArgumentParser(
        prog="belt runner-pin",
        description="Check every runs-on in the tracked workflows and templates",
    )
    parser.parse_args(argv)
    names = [*selections.selected("workflows"), *selections.selected("templates")]
    if not names:
        return skipped("no workflows")
    bad: list[str] = []
    for name in names:
        try:
            bad.extend(offences(name))
        except decoded.UndecodableError as err:
            raise findings.RefusedError(
                str(err), subject=name, status=EXIT_ERROR
            ) from err
    if bad:
        listed = "".join(f" {each}" for each in bad)
        findings.finding("", f"floating or unpinned runner labels:{listed}", TAIL)
        return EXIT_RED
    print(
        "lint:runner-pin: every runs-on pinned or matrix-indirected, no floating labels"
    )
    return 0
