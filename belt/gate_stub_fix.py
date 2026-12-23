"""Rewrite a gate stub's concurrency lines to the ones lint:gate-stub wants.

Org canon — the write-mode sibling of lint:gate-stub (#1617). The stub's
concurrency block lives in each repository's own workflow, where neither
the shared workflow nor Renovate reaches it, so when the canon changes
the wanted group every repository's pin bump turns the lint red. This
makes that bump `mise run fix` instead of a hand edit.

It judges the files the lint judges — each tracked workflow
(belt/selections.py's) that calls the canon's `ci.yml`
(`identity.repository()`) and runs on `pull_request`; none tracked is
a skip, said so (#2706) — and in each one touches
only the top-level `concurrency:` block's `group` and
`cancel-in-progress` lines: a wrong line is rewritten in place, its
indent and any trailing comment kept; a missing one is written at the
end of the block; a right one is left byte for byte. A caller with no
concurrency block is named and left as it is: where to put a block in
someone's workflow is a decision, not a rewrite. That is said, not a
finding, and the status is 0: lint:gate-stub reds the absent lines,
and a fixer leaves what it cannot write to its lint (#2496).

The wanted text, and the reading of a workflow (which one is a caller,
which lines are its top-level block, which of them is already right),
are this module's, and lint:gate-stub imports them: the fixer sees each
line exactly as its lint does, so what it leaves is what the lint
reports (#2496). The rows in tests/repo/test_gate_stub_fix.py run this
helper and then the lint on its output.
"""

import argparse
import io
import re
from pathlib import Path

from belt import decoded, identity, selections
from belt.skipped import skipped

NAME = "fix:gate-stub"

KEY = "github.event.pull_request.number || format('{0}-{1}', github.ref, github.sha)"
GROUP = "${{ github.workflow }}-${{ " + KEY + " }}"
CANCEL = "${{ github.event_name == 'pull_request' }}"

WANT_CANCEL = f"cancel-in-progress: {CANCEL}"
# The keys a caller's concurrency block holds, each with its wanted
# value, in the order written.
WANTED = {"group": GROUP, "cancel-in-progress": CANCEL}

# grep's [[:space:]] within one line, as the lint has always read it.
BLANKS = " \t\r\f\v"
SPACE = f"[{BLANKS}]"
PULL_REQUEST = re.compile(rf"^{SPACE}*pull_request")
BLOCK = re.compile(r"^concurrency:[ \t]*(#.*)?$")
LINE = re.compile(
    rf"^(?P<indent>{SPACE}+)(?P<key>group|cancel-in-progress):"
    rf".*?(?P<comment>{SPACE}+#.*)?$",
)


def caller(lines: list[str], canon: str) -> bool:
    """Say whether a workflow is a gate caller.

    Returns:
        True when it calls the canon's ci.yml and runs on pull_request.

    """
    uses = re.compile(
        rf"uses:{SPACE}*({re.escape(canon)}/|\./)\.github/workflows/ci\.ya?ml"
    )
    return any(uses.search(line) for line in lines) and any(
        PULL_REQUEST.search(line) for line in lines
    )


def bare(line: str) -> str:
    """Drop a line's indent, a trailing comment and trailing blanks, as sed did.

    Returns:
        The line as compared.

    """
    return re.sub(rf"{SPACE}+#.*", "", line.lstrip()).rstrip(BLANKS)


def right(key: str, line: str) -> bool:
    """Say whether one concurrency line is already a wanted one.

    Returns:
        True for a group line carrying the key anywhere, its comment
        included, or a cancel line that is the wanted one once bare.

    """
    if key == "group":
        return KEY in line
    return bare(line) == WANT_CANCEL


def block(lines: list[str]) -> range | None:
    """Find the lines of the workflow's top-level concurrency block.

    The block runs to its last indented line: a blank line or a comment
    at column 0 does not end it, and one after its last line is not its.

    Returns:
        The indexes of the lines under `concurrency:`, or None when the
        workflow has no top-level block.

    """
    start = next((i for i, line in enumerate(lines) if BLOCK.match(line)), None)
    if start is None:
        return None
    end = start + 1
    for i, line in enumerate(lines[end:], end):
        if not line.strip() or line.startswith("#"):
            continue
        if not line.startswith((" ", "\t")):
            break
        end = i + 1
    return range(start + 1, end)


def fix(text: str) -> str | None:
    """Rewrite the top-level concurrency block of one caller.

    Returns:
        The new text, or None when the file has no top-level block.

    """
    # A line ends at a newline alone, as the lint's do; splitlines() has more.
    lines = io.StringIO(text).readlines()
    held = block(lines)
    if held is None:
        return None
    seen = set()
    indent = "  "
    for i in held:
        match = LINE.match(lines[i])
        if match is None:
            continue
        key = match["key"]
        seen.add(key)
        indent = match["indent"]
        if not right(key, lines[i].removesuffix("\n")):
            comment = match["comment"] or ""
            lines[i] = f"{indent}{key}: {WANTED[key]}{comment}\n"
    missing = [
        f"{indent}{key}: {value}\n" for key, value in WANTED.items() if key not in seen
    ]
    if missing and not lines[held.stop - 1].endswith("\n"):
        lines[held.stop - 1] += "\n"
    lines[held.stop : held.stop] = missing
    return "".join(lines)


def main(argv: list[str]) -> int:
    """Fix every gate caller among the tracked workflows.

    Returns:
        0, whether or not a caller had no concurrency block to rewrite,
        or there is no workflow; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt gate-stub-fix",
        description="Fix every tracked gate caller",
    ).parse_args(argv)
    workflows = selections.selected("workflows")
    if not workflows:
        return skipped("no workflows")
    canon = identity.repository()
    refused = []
    for path in map(Path, workflows):
        text = decoded.load_text(path.read_bytes())
        if not caller(text.split("\n"), canon):
            continue
        new = fix(text)
        if new is None:
            refused.append(str(path))
        elif new != text:
            path.write_text(new)
            print(f"{NAME}: rewrote the concurrency lines in {path}")
    if refused:
        print(
            f"{NAME}: no top-level concurrency block to rewrite, so none was"
            " written; add one by hand under the triggers:\n"
            "  concurrency:\n"
            f"    group: {GROUP}\n"
            f"    cancel-in-progress: {CANCEL}\n"
            f"  in: {' '.join(refused)}"
        )
    else:
        print(f"{NAME}: ok")
    return 0
