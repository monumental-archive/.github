"""lint:gate-stub: a gate stub's triggers and concurrency fit the gate (#427).

The task's comment in mise/config.toml has the history; this is its
logic (#1911). The workflows are belt/selections.py's, tracked; none
is a skip, said so (#2706). The canon is `identity.repository()`
(#579). A gate caller is a workflow with a line calling the canon's
`ci.yml` (`uses: <canon>/.github/workflows/ci.yml`, or `./` from the
canon itself) and a line starting `pull_request`. Each one is held to
three requirements, each red with its own message:

  the `edited` type (#427): a `- edited` item or a `types:` line naming
  it, so a title or base edit re-runs the gate;
  a `merge_group:` trigger (#1117), indented, so a queued entry's own
  run starts;
  the concurrency lines (#1195, #1617): every `group:` line carries the
  wanted key and every `cancel-in-progress:` line, its indent and a
  trailing comment dropped, is exactly the wanted one; no line of
  either is red too.

The wanted text and the reading of a line are fix:gate-stub's, imported
from belt/gate_stub_fix.py, so the lint and its write-mode sibling hold
one text and see each line alike (#2496).

Usage:
  belt gate-stub

Each workflow is read as UTF-8, strictly; lines split on the newline
alone, as grep's. A workflow that cannot be read is the one refusal,
the file its subject. Exit 0 with one line, 1 with each unmet
requirement's message, 2 on a usage or read error. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from belt import decoded, findings, gate_stub_fix, identity, selections
from belt.skipped import skipped

EXIT_RED = 1
EXIT_ERROR = 2
SPACE = gate_stub_fix.SPACE
EDITED = re.compile(rf"^{SPACE}*-{SPACE}*edited|types:[^#]*\bedited\b")
MERGE_GROUP = re.compile(rf"^{SPACE}+merge_group:")


def grouped(lines: list[str]) -> bool:
    """Judge the concurrency lines of one caller.

    Returns:
        True when each concurrency key has at least one line, and every
        line of it is a wanted one: every group line carries the key and
        every cancel line is the wanted one.

    """
    for key in gate_stub_fix.WANTED:
        keyed = [line for line in lines if re.match(rf"{SPACE}*{key}:", line)]
        if not keyed or not all(gate_stub_fix.right(key, line) for line in keyed):
            return False
    return True


def report(bad: str, unqueued: str, ungrouped: str) -> int:
    """Print each unmet requirement's message.

    Returns:
        0 when none is unmet, EXIT_RED otherwise.

    """
    if bad:
        findings.finding(
            "",
            "gate caller's pull_request trigger lacks the edited type,",
            [
                "so title/base edits keep a stale verdict (#427). Set",
                f"types: [opened, synchronize, reopened, edited] in:{bad}",
            ],
        )
    if unqueued:
        findings.finding(
            "",
            "gate caller has no merge_group trigger, so the merge",
            [
                "queue's own run never starts and a queued pull request waits for a",
                'check that cannot report (#1117). Under "on": add',
                "  merge_group:",
                "    types:",
                "      - checks_requested",
                f"in:{unqueued}",
            ],
        )
    if ungrouped:
        findings.finding(
            "",
            "gate caller's concurrency group is shared: a merged pull",
            [
                (
                    "request's event cancels the push gate (#1195), a push"
                    " replaces the one"
                ),
                (
                    "pending (#1617). Run mise run fix:gate-stub, or set under"
                    " concurrency:"
                ),
                f"  group: {gate_stub_fix.GROUP}",
                f"  cancel-in-progress: {gate_stub_fix.CANCEL}",
                f"in:{ungrouped}",
            ],
        )
    if bad or unqueued or ungrouped:
        return EXIT_RED
    print("lint:gate-stub: ok")
    return 0


def main(argv: list[str]) -> int:
    """Judge every gate caller among the tracked workflows.

    Returns:
        0 when every caller meets the three requirements, or there is no
        workflow; EXIT_RED when one does not; argparse's 2 on a usage
        error.

    Raises:
        findings.RefusedError: a workflow cannot be read, status EXIT_ERROR.

    """
    argparse.ArgumentParser(
        prog="belt gate-stub", description="Judge every tracked gate caller"
    ).parse_args(argv)
    workflows = selections.selected("workflows")
    if not workflows:
        return skipped("no workflows")
    canon = identity.repository()
    bad = unqueued = ungrouped = ""
    for name in workflows:
        try:
            lines = decoded.load_text(Path(name).read_bytes()).split("\n")
        except (OSError, decoded.UndecodableError) as err:
            raise findings.RefusedError(
                str(err), subject=name, status=EXIT_ERROR
            ) from err
        if not gate_stub_fix.caller(lines, canon):
            continue
        if not any(EDITED.search(line) for line in lines):
            bad += f" {name}"
        if not any(MERGE_GROUP.search(line) for line in lines):
            unqueued += f" {name}"
        if not grouped(lines):
            ungrouped += f" {name}"
    return report(bad, unqueued, ungrouped)
