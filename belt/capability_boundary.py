"""lint:capability-boundary: no caller-code workflow holds a signing identity.

The org's SLSA Build L3 boundary, made mechanical. A workflow that
declares `workflow_call` (the machine-checkable proxy for "runs caller
code") and grants `id-token: write` is red unless it carries a
`capability-boundary:` marker saying why it runs none. The task's
comment in mise/config.toml has the reasons; this is its logic (#1911).

Three line tests, each on one line of the file:

  `workflow_call:` as a key, anywhere in the file;
  a real grant: `id-token:` then `write`, with no `#` before it on its
  line, so prose about the grant is not one;
  a marker: a comment line whose FIRST token is `capability-boundary:`
  (#676), so prose about the marker is not one.

Scope is per FILE: one marker covers every grant in it.

Usage:
  belt capability-boundary

The workflows are the tracked ones (belt/selections.py's `workflows`);
with none, the command says it skipped. Each is read as UTF-8,
strictly. Exit 0 with one line, 1 with every unmarked file named, 2 on
a usage or read error, the refusal naming the file. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from belt import decoded, findings, selections
from belt.skipped import skipped

EXIT_ERROR = 2
# grep's [[:space:]] within one line. load_text reads a CRLF or a lone CR
# as a newline, so a line holds no CR.
SPACE = r"[ \t\r\f\v]"
CALLED = re.compile(rf"^{SPACE}*workflow_call:")
GRANT = re.compile(rf"^[^#]*id-token:{SPACE}*write")
MARKER = re.compile(rf"^{SPACE}*#{SPACE}*capability-boundary:")


def any_line(pattern: re.Pattern[str], lines: list[str]) -> bool:
    """Say whether one line of a file matches a pattern from its start.

    Returns:
        True when some line matches.

    """
    return any(pattern.search(line) for line in lines)


def unmarked(text: str) -> bool:
    """Judge one workflow against the boundary.

    Returns:
        True when it is called, grants id-token and carries no marker.

    """
    lines = text.split("\n")
    return (
        any_line(CALLED, lines)
        and any_line(GRANT, lines)
        and not any_line(MARKER, lines)
    )


def main(argv: list[str]) -> int:
    """Judge every tracked workflow.

    Returns:
        0 when none breaches the boundary, or there is none to judge;
        argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: a workflow that cannot be read (status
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
            text = decoded.load_text(Path(name).read_bytes())
        except (OSError, decoded.UndecodableError) as err:
            raise findings.RefusedError(
                str(err), subject=name, status=EXIT_ERROR
            ) from err
        if unmarked(text):
            bad += f" {name}"
    if bad:
        raise findings.RefusedError(
            "workflow_call workflow holds id-token",
            [f"without a capability-boundary marker:{bad}"],
        )
    print("lint:capability-boundary: ok")
    return 0
