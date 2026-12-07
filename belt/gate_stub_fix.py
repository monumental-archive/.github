"""Rewrite a gate stub's concurrency lines to the ones lint:gate-stub wants.

Org canon — the write-mode sibling of lint:gate-stub (#1617). The stub's
concurrency block lives in each repository's own workflow, where neither
the shared workflow nor Renovate reaches it, so when the canon changes
the wanted group every repository's pin bump turns the lint red. This
makes that bump `mise run fix` instead of a hand edit.

It judges the files the lint judges — each workflow that calls the
canon's `ci.yml` and runs on `pull_request` — and in each one touches
only the top-level `concurrency:` block's `group` and
`cancel-in-progress` lines: a wrong line is rewritten in place, its
indent and any trailing comment kept; a missing one is written at the
end of the block; a right one is left byte for byte. A caller with no
concurrency block is named and left as it is: where to put a block in
someone's workflow is a decision, not a rewrite. That is said, not a
finding, and the status is 0: lint:gate-stub reds the absent lines,
and a fixer leaves what it cannot write to its lint (#2496).

The wanted text, and the reading of a line (which workflow is a caller,
which concurrency line is already right), are this module's, and
lint:gate-stub imports them: the fixer sees each line exactly as its
lint does, so what it leaves is what the lint reports (#2496). The rows
in tests/test_gate_stub_fix.py run this helper and then the lint on its
output.
"""

import argparse
import re
from pathlib import Path

from belt import decoded
from belt.arguments import repository

NAME = "fix:gate-stub"

KEY = "github.event.pull_request.number || format('{0}-{1}', github.ref, github.sha)"
GROUP = "${{ github.workflow }}-${{ " + KEY + " }}"
CANCEL = "${{ github.event_name == 'pull_request' }}"

WANT_CANCEL = f"cancel-in-progress: {CANCEL}"
# The concurrency keys a caller's block holds, in the order written.
KEYS = ("group", "cancel-in-progress")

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


def wanted(key: str) -> str:
    """Return the wanted value for a key.

    Returns:
        The group or the cancel expression.

    """
    return GROUP if key == "group" else CANCEL


def fix(text: str) -> str | None:
    """Rewrite the top-level concurrency block of one caller.

    Returns:
        The new text, or None when the file has no top-level block.

    """
    lines = text.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if BLOCK.match(line)), None)
    if start is None:
        return None
    end = next(
        (
            i
            for i in range(start + 1, len(lines))
            if lines[i][:1] not in {" ", "\t"} and lines[i].strip()
        ),
        len(lines),
    )
    # The block's own line is not blank, so this stops there at the latest.
    while not lines[end - 1].strip():
        end -= 1
    seen = set()
    indent = "  "
    for i in range(start + 1, end):
        match = LINE.match(lines[i])
        if match is None:
            continue
        key = match["key"]
        seen.add(key)
        indent = match["indent"]
        if not right(key, lines[i].removesuffix("\n")):
            comment = match["comment"] or ""
            lines[i] = f"{indent}{key}: {wanted(key)}{comment}\n"
    missing = [f"{indent}{key}: {wanted(key)}\n" for key in KEYS if key not in seen]
    if missing and not lines[end - 1].endswith("\n"):
        lines[end - 1] += "\n"
    lines[end:end] = missing
    return "".join(lines)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    canon: str
    files: list[str]


def main(argv: list[str]) -> int:
    """Fix every gate caller named on the command line.

    Returns:
        0, whether or not a caller had no concurrency block to rewrite.

    """
    parser = argparse.ArgumentParser(
        prog="belt gate-stub-fix",
        description="Fix every gate caller named on the command line",
    )
    parser.add_argument("canon", type=repository, metavar="OWNER/REPO")
    parser.add_argument("files", nargs="*", metavar="WORKFLOW")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    refused = []
    for path in map(Path, args.files):
        text = decoded.load_text(path.read_bytes())
        if not caller(text.split("\n"), args.canon):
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
