"""lint:input-forwarding: every local caller forwards every universal input (#305).

The task's file has the reasons (the #299
class, why the contract is declared where an input is BORN, the
arbitre interlock, why the scope is local `uses: $/` callers only);
this is its logic.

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

Each is read from the parsed document (belt/workflow_yaml.py, #3455),
so the way a workflow is typed changes no answer. A marker is a comment
that opens with `forwarding:`, a whole line or the end of one, and it
belongs to the declaration it stands in, not to the key yq attaches it
to:

- a declaration runs from its key's line to the line before the next
  key that is not under it, or to the file's end; the last marker in it
  is the one that holds;
- below the last input (or secret), a comment that is its whole line is
  that input's only where it stands right of the `inputs:` (or
  `secrets:`) key.

A workflow is known by its file name, as the
`uses: $/.github/workflows/<name>` that calls it names it.

Usage:
  belt input-forwarding

The workflows are the tracked ones (belt/selections.py's `workflows`).
Exit 0 with one line (a skip names why), 1 with the findings and a
refusal for each file that cannot be read or parsed, each its own, 2 on
a usage error. Stdlib only, and yq.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from belt import decoded, findings, selections, workflow_command, workflow_yaml
from belt.skipped import skipped

TASK = "lint:input-forwarding"
LOCAL = "$/.github/workflows/"
DEFAULT = "forwarding-default: discretionary"
MARKERS = ("universal", "discretionary")
# The key of `workflow_call` that declares a kind, and the job's own key
# that forwards it.
DECLARED_BY = {"inputs": "input", "secrets": "secret"}
FORWARDED_BY = {"input": "with", "secret": "secrets"}


@dataclass(frozen=True)
class Declared:
    """One input or secret a `workflow_call` workflow declares, and its marker."""

    kind: str
    name: str
    # One of MARKERS; None where it carries none.
    marker: str | None


@dataclass(frozen=True)
class Call:
    """One job that calls a local reusable workflow."""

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


@dataclass(frozen=True)
class Workflow:
    """What one workflow declares and calls."""

    file: str
    declared: list[Declared]
    # Whether the file excuses its unmarked declarations.
    defaulted: bool
    calls: list[Call]


def marker(
    path: str, nodes: list[workflow_yaml.Node], remarks: list[workflow_yaml.Remark]
) -> str | None:
    """Read the marker standing in one declaration, by its `/`-joined path.

    A declaration that has no key of its own in the file (its mapping is
    an alias) has no place for one.

    Returns:
        The last one's word, or None.

    """
    keys = [node for node in nodes if node.key]
    paths = [node.path for node in keys]
    if path not in paths:
        return None
    at = paths.index(path)
    section = path.rpartition("/")[0]
    after = next(
        (node for node in keys[at + 1 :] if not node.path.startswith(f"{path}/")), None
    )
    last = after is None or not after.path.startswith(f"{section}/")
    margin = keys[paths.index(section)].column
    said = [
        word
        for remark in remarks
        if keys[at].line <= remark.line
        and (after is None or remark.line < after.line)
        and not (last and remark.whole and remark.column <= margin)
        for word in MARKERS
        if remark.text.startswith(f"forwarding: {word}")
    ]
    return said[-1] if said else None


def calls(document: dict[str, object]) -> list[Call]:
    """Read the jobs of one workflow that call a local reusable workflow.

    Returns:
        A Call per job, in file order.

    """
    out = []
    for job, holder in workflow_yaml.jobs(document).items():
        reference = holder.get("uses")
        if isinstance(reference, str) and reference.startswith(LOCAL):
            out.append(Call(job, reference.removeprefix(LOCAL), holder))
    return out


def read(name: str) -> Workflow:
    """Read one workflow.

    A file that cannot be read or parsed is `workflow_yaml`'s refusal.

    Returns:
        What it declares, in file order, and what it calls.

    """
    document = workflow_yaml.document(name)
    call = workflow_yaml.events(document).get("workflow_call", {})
    nodes = workflow_yaml.nodes(name)
    remarks = workflow_yaml.remarks(name)
    return Workflow(
        file=name,
        declared=[
            Declared(
                DECLARED_BY[section],
                key,
                marker(f"on/workflow_call/{section}/{key}", nodes, remarks),
            )
            for section, held in decoded.as_object(call, "on.workflow_call").items()
            if section in DECLARED_BY and decoded.is_object(held)
            for key in held
        ],
        defaulted=any(remark.text.startswith(DEFAULT) for remark in remarks),
        calls=calls(document),
    )


def judge(workflows: list[Workflow]) -> list[tuple[str, str]]:
    """Find every unmarked declaration and every unforwarded key.

    Returns:
        (subject, message) per finding, unmarked declarations first.

    """
    known = {Path(workflow.file).name: workflow for workflow in workflows}
    called = {call.callee for workflow in workflows for call in workflow.calls}
    unmarked = [
        ("", f"{d.kind} {d.name} in {base} carries no forwarding marker")
        for base, workflow in known.items()
        if base in called and not workflow.defaulted
        for d in workflow.declared
        if d.marker is None
    ]
    unforwarded = [
        (
            f"{workflow.file}:{call.job}",
            f"does not forward universal {d.kind} {d.name} of {call.callee}",
        )
        for workflow in workflows
        for call in workflow.calls
        if call.callee in known
        for d in known[call.callee].declared
        if d.marker == "universal" and not call.forwards(d.kind, d.name)
    ]
    return unmarked + unforwarded


def main(argv: list[str]) -> int:
    """Read every tracked workflow and judge its local call sites.

    A workflow that cannot be read is refused by name and hides no
    other: the readable ones are still judged, and every refusal is
    raised together (#2500).

    Returns:
        0 when every universal key is forwarded, or there is nothing to
        judge; argparse's 2 on a usage error.

    Raises:
        ExceptionGroup: one `findings.RefusedError` per unreadable
            workflow, then one per finding, in that order.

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
    held: list[Workflow] = []
    for name in workflows:
        try:
            held.append(read(name))
        except decoded.UndecodableError as err:
            refused.append(findings.RefusedError(str(err), subject=name))
    refused += [
        findings.RefusedError(message, subject=subject)
        for subject, message in judge(held)
    ]
    if refused:
        raise ExceptionGroup(TASK, refused)
    if not any(workflow.calls for workflow in held):
        return skipped("no local reusable-workflow callers")
    workflow_command.say(
        f"{TASK}: every universal input is forwarded at every local call site"
    )
    return 0
