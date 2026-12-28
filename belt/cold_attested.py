"""lint:cold-attested: a workflow's caches each carry a marker, an action has none.

A cache on an attested path is state injected into the build that no
provenance captures, so a cache must say why its path is unattested
with an `unattested-path:` marker. The task's comment in
mise/config.toml has the rule's history and its four marker rules
(#676, #732); this is its logic (#1911).

Each file is read parsed (belt/workflow_yaml.py, #3455), so the way it
is typed changes no answer. A step is a member of a `steps` sequence,
and what it uses and sets are its own keys. A comment is read where it
stands, by its line and column, not by the node yq attaches it to.

In a workflow:

- A comment block is a run of comment lines with no other line in it. A
  comment that ends a line of YAML is in none.
- It is a marker when its FIRST line's first token is
  `unattested-path:`, and the marker authorises the step that starts on
  the line below the block, at the block's own column, that step alone.
  A marker followed by a blank line, or by anything else, introduces no
  step and is red; one that ends with its file is dropped with it.
- `uses: actions/cache…` declares a cache, and is red without a marker.
- `uses: jdx/mise-action@` and `uses: actions/setup-…` cache by
  default: the step must say `cache: false` or carry a marker.
- A marker on a step that declares no cache is red.

In an action definition no marker is accepted (#3124). Its steps join
whichever job calls it, in any repository, so it has no path of its own
to call unattested:

- a line that is all comment, and whose first token is `unattested-path:` is
  red, on any line of its block, and authorises nothing;
- a step that declares a cache is red;
- a step that caches by default must say `cache: false`.

Usage:
  belt cold-attested

The files are the tracked workflows and action definitions
(belt/selections.py's `actions`), in git's order; with none, the command
says it skipped. A file of that selection that is not in `workflows` is
an action definition. Exit 0 with one summary line, 1 with every finding
named `<file>:<line>`, each its own refusal, a file's by line, 2 on a
usage error or a file that cannot be read or parsed, the refusal naming
the file. Stdlib only, and yq.
"""

from __future__ import annotations

import argparse
import re
from typing import TYPE_CHECKING

from belt import decoded, findings, selections, workflow_yaml
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Iterable

EXIT_ERROR = 2
MARKER = "unattested-path:"
CACHE = "actions/cache"
# What opens the reference of an action that caches by default, and its name.
DEFAULTS = {"jdx/mise-action@": "mise-action", "actions/setup-": "actions/setup-*"}
# The path of a step, a workflow's or an action's.
STEP = re.compile(r"(?:jobs/[^/]+|runs)/steps/\d+")

NO_CACHE = "unattested-path marker on a step that declares no cache"
NO_STEP = "unattested-path marker introduces no step"
NO_MARKER = "actions/cache step carries no unattested-path marker"
DEFAULT = "{} step does not say `cache: false` and carries no unattested-path marker"
MARKER_IN_ACTION = (
    "unattested-path marker in an action: an action has no path of its own,"
    " and a cache belongs to the workflow that runs it"
)
CACHE_IN_ACTION = (
    "actions/cache step in an action: a cache belongs to the workflow that runs it"
)
DEFAULT_IN_ACTION = "{} step in an action does not say `cache: false`"
CLEAN = (
    "lint:cold-attested: every cache declaration carries its own unattested-path marker"
)


def blocks(
    remarks: Iterable[workflow_yaml.Remark],
) -> list[list[workflow_yaml.Remark]]:
    """Gather the comments that are whole lines into runs of consecutive lines.

    Returns:
        Each run, in file order.

    """
    out: list[list[workflow_yaml.Remark]] = []
    for remark in remarks:
        if not remark.whole:
            continue
        if out and out[-1][-1].line + 1 == remark.line:
            out[-1].append(remark)
        else:
            out.append([remark])
    return out


def says_no_cache(step: dict[str, object]) -> bool:
    """Say whether a step sets its action's `cache` input to false.

    Returns:
        True when it does.

    """
    held = step.get("with")
    return decoded.is_object(held) and held.get("cache") is False


def by_default(used: workflow_yaml.Uses | None) -> str | None:
    """Name the action a step leaves to cache by default.

    Returns:
        The action's name, or None where the step uses no such action,
        or says `cache: false`.

    """
    if used is None or says_no_cache(used.holder):
        return None
    return next(
        (name for start, name in DEFAULTS.items() if used.reference.startswith(start)),
        None,
    )


def introduced(
    remarks: Iterable[workflow_yaml.Remark], steps: Iterable[workflow_yaml.Node]
) -> tuple[set[str], list[tuple[int, str]]]:
    """Find the step each marker of a workflow authorises.

    Returns:
        The paths of the authorised steps, and a line and a message per
        marker that introduces no step.

    """
    places = {(step.line, step.column): step.path for step in steps}
    marked: set[str] = set()
    found: list[tuple[int, str]] = []
    for block in blocks(remarks):
        first, last = block[0], block[-1]
        if not first.text.startswith(MARKER):
            continue
        step = places.get((last.line + 1, first.column))
        if step is not None:
            marked.add(step)
        elif last.after != "end":
            found.append((first.line, NO_STEP))
    return marked, found


def verdict(
    step: workflow_yaml.Node,
    used: workflow_yaml.Uses | None,
    *,
    marked: bool,
    action: bool,
) -> list[tuple[int, str]]:
    """Judge one step, by what it uses and whether a marker authorises it.

    Returns:
        A line and a message for its finding; none for a clean step.

    """
    if used is not None and used.reference.startswith(CACHE):
        return [] if marked else [(used.line, CACHE_IN_ACTION if action else NO_MARKER)]
    default = by_default(used)
    if marked:
        return [(step.line, NO_CACHE)] if default is None else []
    if default is None:
        return []
    unsaid = DEFAULT_IN_ACTION if action else DEFAULT
    return [(step.line, unsaid.format(default))]


def judged(name: str, *, action: bool) -> list[tuple[int, str]]:
    """Judge one workflow, or one action definition.

    A file that cannot be read or parsed is `workflow_yaml`'s refusal.

    Returns:
        A line and a message per finding, by line.

    """
    remarks = workflow_yaml.remarks(name)
    used = {one.path: one for one in workflow_yaml.uses(name)}
    steps = [
        node
        for node in workflow_yaml.nodes(name)
        if not node.key and STEP.fullmatch(node.path)
    ]
    marked: set[str] = set()
    if action:
        found = [
            (remark.line, MARKER_IN_ACTION)
            for remark in remarks
            if remark.whole and remark.text.startswith(MARKER)
        ]
    else:
        marked, found = introduced(remarks, steps)
    for step in steps:
        found += verdict(
            step, used.get(step.path), marked=step.path in marked, action=action
        )
    return sorted(found)


def main(argv: list[str]) -> int:
    """Check every tracked workflow and action.

    Returns:
        0 when every cache a workflow declares carries its own marker and
        no action declares one, or there is no file to check; argparse's
        2 on a usage error.

    Raises:
        ExceptionGroup: one `findings.RefusedError` per finding, named
            `<file>:<line>`, a file's by line.
        findings.RefusedError: a file that cannot be read or parsed
            (status EXIT_ERROR, naming it).

    """
    parser = argparse.ArgumentParser(
        prog="belt cold-attested", description="Check every tracked workflow and action"
    )
    parser.parse_args(argv)
    files = selections.selected("actions")
    if not files:
        return skipped("no workflows or actions")
    workflows = selections.selected("workflows")
    found: list[findings.RefusedError] = []
    for name in files:
        try:
            said = judged(name, action=name not in workflows)
        except decoded.UndecodableError as err:
            raise findings.RefusedError(
                str(err), subject=name, status=EXIT_ERROR
            ) from err
        found += [
            findings.RefusedError(message, subject=f"{name}:{line}")
            for line, message in said
        ]
    if found:
        raise ExceptionGroup("lint:cold-attested", found)
    print(CLEAN)
    return 0
