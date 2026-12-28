"""lint:input-forwarding: every local caller forwards every universal input (#305).

The task's comment in mise/config.toml has the reasons (the #299
class, why the contract is declared where an input is BORN, the
actionlint interlock, why the scope is local `uses: ./` callers only);
this is its walk.

Every input and secret of a `workflow_call` workflow that some local
caller calls carries a marker comment on its declaration (or a later
line of it): `# forwarding: universal` (every local caller must set the
key) or `# forwarding: discretionary`. A file may declare
`# forwarding-default: discretionary` once, which excuses its unmarked
declarations. Red, one finding each:

- `<kind> <name> in <callee> carries no forwarding marker`, for an
  unmarked declaration of a called workflow with no file-level default;
- `<file>:<job>: does not forward universal <kind> <name> of <callee>`,
  for a local call site whose `with:` (or `secrets:`) lacks a universal
  key. `secrets: inherit` forwards every secret.

The walk is keyed on indentation, the canon's two-space style, which
actionlint holds ahead of this in the same gate. A workflow is known by
its file name, as the `uses: ./.github/workflows/<name>` that calls it
names it.

Usage:
  belt input-forwarding

The workflows are the tracked ones (belt/selections.py's `workflows`).
Exit 0 with one line (a skip names why), 1 with the findings, each its
own refusal, 2 on a usage error. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from pathlib import Path

from belt import decoded, findings, selections, workflow_yaml
from belt.skipped import skipped

TASK = "lint:input-forwarding"
LOCAL = "./.github/workflows/"
KEY = r"[A-Za-z0-9_-]+"
DECLARED = re.compile(rf"^      ({KEY}):")
DEFAULT = "# forwarding-default: discretionary"
# The kind of key a declaration is, and the job's own key that forwards it.
FORWARDED_BY = {"input": "with", "secret": "secrets"}


@dataclass
class Declared:
    """One input or secret a `workflow_call` workflow declares."""

    base: str
    kind: str
    name: str
    marker: str = ""


@dataclass
class Call:
    """One job that calls a local reusable workflow."""

    file: str
    job: str
    callee: str
    holder: dict[str, object]

    def forwards(self, kind: str, name: str) -> bool:
        """Say whether the job sets a key of its callee, or inherits every secret.

        Returns:
            True when it does.

        """
        held = self.holder.get(FORWARDED_BY[kind])
        if decoded.is_object(held):
            return name in held
        return kind == "secret" and held == "inherit"


@dataclass
class Walk:
    """What the walk read from every workflow."""

    declared: list[Declared] = field(default_factory=list[Declared])
    calls: list[Call] = field(default_factory=list[Call])
    defaulted: set[str] = field(default_factory=set[str])


@dataclass
class Place:
    """Where the walk stands in one file."""

    in_call: bool = False
    section: str = ""
    current: Declared | None = None
    in_jobs: bool = False


def opens(line: str, depth: int) -> bool:
    """Say whether a line's first `depth` characters are spaces and the next is not.

    Returns:
        True when a key (or anything but a space) stands at `depth`.

    """
    return line.startswith(" " * depth) and line[depth : depth + 1] not in {"", " "}


def declaration(walk: Walk, place: Place, base: str, line: str) -> None:
    """Read one line inside `on.workflow_call`."""
    if line.startswith("    inputs:"):
        place.section, place.current = "input", None
        return
    if line.startswith("    secrets:"):
        place.section, place.current = "secret", None
        return
    if opens(line, 4):
        place.section, place.current = "", None
    if not place.section:
        return
    match = DECLARED.match(line)
    if match is not None:
        place.current = Declared(base, place.section, match.group(1))
        walk.declared.append(place.current)
    if place.current is not None:
        if "# forwarding: universal" in line:
            place.current.marker = "universal"
        if "# forwarding: discretionary" in line:
            place.current.marker = "discretionary"  # pragma: no mutate -- read only as marked and not universal


def calls(name: str, document: dict[str, object]) -> list[Call]:
    """Read the jobs of one workflow that call a local reusable workflow.

    Returns:
        A Call per job, in file order.

    """
    out = []
    for job, holder in workflow_yaml.jobs(document).items():
        reference = holder.get("uses")
        if isinstance(reference, str) and reference.startswith(LOCAL):
            out.append(Call(name, job, reference.removeprefix(LOCAL), holder))
    return out


def read(walk: Walk, name: str, text: str) -> None:
    """Walk one workflow's lines into `walk`."""
    base = Path(name).name
    place = Place()
    for line in text.split("\n"):
        if opens(line, 0):
            place = Place(in_jobs=line.startswith("jobs:"))
        if line.startswith("  workflow_call:") and not place.in_jobs:
            place.in_call = True
            continue
        if place.in_call and opens(line, 2):
            place.in_call = False  # pragma: no mutate -- None reads as False
        if DEFAULT in line:
            walk.defaulted.add(base)
        if place.in_call:
            declaration(walk, place, base, line)


def judge(walk: Walk) -> list[tuple[str, str]]:
    """Find every unmarked declaration and every unforwarded key.

    Returns:
        (subject, message) per finding, unmarked declarations first.

    """
    called = {call.callee for call in walk.calls}
    unmarked = [
        ("", f"{d.kind} {d.name} in {d.base} carries no forwarding marker")
        for d in walk.declared
        if not d.marker and d.base in called and d.base not in walk.defaulted
    ]
    unforwarded = [
        (
            f"{call.file}:{call.job}",
            f"does not forward universal {d.kind} {d.name} of {call.callee}",
        )
        for call in walk.calls
        for d in walk.declared
        if d.base == call.callee
        and d.marker == "universal"
        and not call.forwards(d.kind, d.name)
    ]
    return unmarked + unforwarded


def main(argv: list[str]) -> int:
    """Walk every tracked workflow and judge its local call sites.

    A workflow that cannot be read is refused by name and stops only
    its own walk: the readable ones are still judged, and every refusal
    is raised together (#2500).

    Returns:
        0 when every universal key is forwarded, or there is nothing to
        judge; argparse's 2 on a usage error.

    Raises:
        ExceptionGroup: one `findings.RefusedError` per unreadable
            workflow, then one per finding of the walk, in that order.

    """
    parser = argparse.ArgumentParser(
        prog="belt input-forwarding",
        description="Judge every local reusable-workflow call site's forwarding",
    )
    parser.parse_args(argv)
    workflows = selections.selected("workflows")
    if not workflows:
        return skipped("no workflows")
    refused: list[findings.RefusedError] = []
    walk = Walk()
    for name in workflows:
        try:
            walk.calls += calls(name, workflow_yaml.document(name))
        except decoded.UndecodableError as err:
            refused.append(findings.RefusedError(str(err), subject=name))
            continue
        read(walk, name, decoded.text_file(Path(name)))
    refused += [
        findings.RefusedError(message, subject=subject)
        for subject, message in judge(walk)
    ]
    if refused:
        raise ExceptionGroup(TASK, refused)
    if not walk.calls:
        return skipped("no local reusable-workflow callers")
    print(f"{TASK}: every universal input is forwarded at every local call site")
    return 0
