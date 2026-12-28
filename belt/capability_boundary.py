"""lint:capability-boundary: no caller-code workflow holds a signing identity.

The org's SLSA Build L3 boundary, made mechanical. A workflow that
declares `workflow_call` (the machine-checkable proxy for "runs caller
code") and grants `id-token: write` is red unless it carries a
`capability-boundary:` marker saying why it runs none. The task's
comment in mise/config.toml has the reasons; this is its logic (#1911).

Each test is on the parsed document (belt/workflow_yaml.py, #3453), so
the way a workflow is typed changes no answer:

  it is called when its `on` names `workflow_call`;
  it grants when its own `permissions`, or any job's, hold `id-token:
  write`, which `write-all` does;
  it is marked when a line that is all comment has `capability-boundary:`
  as its FIRST token (#676), so prose about the marker is not one, and
  nor is a comment that ends a line of YAML.

Scope is per FILE: one marker, anywhere in it, covers every grant in it.

Usage:
  belt capability-boundary

The workflows are the tracked ones (belt/selections.py's `workflows`);
with none, the command says it skipped. Exit 0 with one line, 1 with
every unmarked file named, 2 on a usage error or a file that cannot be
read or parsed, the refusal naming the file. Stdlib only, and yq.
"""

from __future__ import annotations

import argparse
import re

from belt import decoded, findings, selections, workflow_yaml
from belt.skipped import skipped

EXIT_ERROR = 2
# yq takes `# ` off a comment's line and leaves a `#` that has no space
# after it, so the token opens the line behind neither, or behind that one.
MARKER = re.compile(r"(#(?! ))?\s*capability-boundary:")


def marked(name: str) -> bool:
    """Say whether some line of a workflow is a comment that opens with the marker.

    Returns:
        True when one does, whatever it is attached to.

    """
    return any(
        MARKER.match(line) is not None
        for remark in workflow_yaml.remarks(name)
        for line in (*remark.head, *remark.foot)
    )


def unmarked(name: str) -> bool:
    """Judge one workflow against the boundary.

    A file that cannot be read or parsed is `workflow_yaml`'s refusal.

    Returns:
        True when it is called, grants id-token and carries no marker.

    """
    document = workflow_yaml.document(name)
    holders = [document, *workflow_yaml.jobs(document).values()]
    return (
        "workflow_call" in workflow_yaml.events(document)
        and any(
            (workflow_yaml.grants(holder) or {}).get("id-token") == "write"
            for holder in holders
        )
        and not marked(name)
    )


def main(argv: list[str]) -> int:
    """Judge every tracked workflow.

    Returns:
        0 when none breaches the boundary, or there is none to judge;
        argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: a workflow that cannot be read or parsed (status
            EXIT_ERROR, naming it), or workflows that breach the
            boundary, each named.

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
    print("lint:capability-boundary: ok")
    return 0
