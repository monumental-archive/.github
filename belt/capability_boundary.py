"""lint:capability-boundary: no caller-code workflow holds a signing identity.

The org's SLSA Build L3 boundary, made mechanical. A workflow that
declares `workflow_call` (the machine-checkable proxy for "runs caller
code") and has a job that holds `id-token: write` is red unless it
carries a `capability-boundary:` marker saying why it runs none. The
task's file has the reasons; this is its logic (#1911).

Each test is on the parsed document (belt/workflow_yaml.py, #3453), so
the way a workflow is typed changes no answer:

  it is called when its `on` names `workflow_call`;
  a job holds what its own `permissions` grant, or the workflow's where
  it states none, and `write-all` grants `id-token: write`; a workflow
  where neither states any is refused, since it does not say (#3516);
  it is marked when a line that is all comment has `capability-boundary:`
  as its FIRST token (#676), so prose about the marker is not one, and
  nor is a comment that ends a line of YAML.

Scope is per FILE: one marker, anywhere in it, covers every job in it.

Usage:
  belt capability-boundary

The workflows are the tracked ones (belt/selections.py's `workflows`);
with none, the command says it skipped. Exit 0 with one line, 1 with
every unmarked file named, 2 on a usage error or a file that is refused
(it cannot be read or parsed, or does not say what a job holds), the
refusal naming the file. Stdlib only, and yq.
"""

from __future__ import annotations

import argparse

from belt import decoded, findings, selections, workflow_command, workflow_yaml
from belt.skipped import skipped

EXIT_ERROR = 2
MARKER = "capability-boundary:"


def marked(name: str) -> bool:
    """Say whether some line of a workflow is a comment that opens with the marker.

    Returns:
        True when one does, wherever it stands.

    """
    return any(
        remark.whole and remark.text.startswith(MARKER)
        for remark in workflow_yaml.remarks(name)
    )


def unmarked(name: str) -> bool:
    """Judge one workflow against the boundary.

    A file that cannot be read or parsed, or that does not say what a
    job of a called workflow holds, is `workflow_yaml`'s refusal.

    Returns:
        True when it is called, a job of it holds id-token and it
        carries no marker.

    """
    document = workflow_yaml.document(name)
    return (
        "workflow_call" in workflow_yaml.events(document)
        and any(
            grants.get("id-token") == "write"
            for grants in workflow_yaml.held(document).values()
        )
        and not marked(name)
    )


def main(argv: list[str]) -> int:
    """Judge every tracked workflow.

    Returns:
        0 when none breaches the boundary, or there is none to judge;
        argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: a workflow that is refused (status EXIT_ERROR,
            naming it), or workflows that breach the boundary, each
            named.

    """
    parser = argparse.ArgumentParser(
        prog="belt capability-boundary", description="Judge every tracked workflow"
    )
    parser.parse_args(argv)
    workflows = selections.selected("workflows")
    if not workflows:
        return skipped("no workflows")
    bad = ""
    for name in workflows:
        try:
            breach = unmarked(name)
        except decoded.UndecodableError as err:
            raise findings.RefusedError(
                str(err), subject=name, status=EXIT_ERROR
            ) from err
        if breach:
            bad += f" {name}"
    if bad:
        raise findings.RefusedError(
            "workflow_call workflow holds id-token",
            [f"without a capability-boundary marker:{bad}"],
        )
    workflow_command.say("lint:capability-boundary: ok")
    return 0
