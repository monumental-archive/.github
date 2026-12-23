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
  the concurrency lines (#1195, #1617), in the workflow's top-level
  `concurrency:` block: every `group:` line carries the wanted key and
  every `cancel-in-progress:` line, its indent and a trailing comment
  dropped, is exactly the wanted one; no block, or no line of either,
  is red too. A line anywhere else, a job's own block included, is not
  judged (#2803).

The wanted text, the reading of the block and the reading of a line are
fix:gate-stub's, imported from belt/gate_stub_fix.py, so the lint and
its write-mode sibling hold one text and see one block (#2496).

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
        True when the top-level block has a line for each concurrency
        key, and every such line is a wanted one.

    """
    held = gate_stub_fix.block(lines)
    if held is None:
        return False
    seen = set()
    for i in held:
        match = gate_stub_fix.LINE.match(lines[i])
        if match is None:
            continue
        if not gate_stub_fix.right(match["key"], lines[i]):
            return False
        seen.add(match["key"])
    return seen == gate_stub_fix.WANTED.keys()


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
                "pending (#1617). Run mise run fix:gate-stub, or set in a top-level",
                "concurrency: block",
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
