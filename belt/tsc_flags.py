"""Hold the org's tsc flags against the pinned compiler (#445, #2191).

`lint:tsc-flags`, moved from its task body with #2191. TypeScript
cannot express its checks as a group minus exclusions: every dial
outside `--strict` is named one at a time in `mise/tsc-flags.txt`. So
every boolean in the "Type Checking" section of the pinned compiler's
own `tsc --all` must be passed there as a flag, or ruled in an
`# adjudicated: <name> — <why>` line. One that is neither is a red, so
a strictness option a toolchain bump adds cannot go unenforced unseen.

tsc missing from the belt is a red (belt/tsconfig.py's). Unconditional:
it checks the org's config, not a repository's code.

Usage: belt tsc-flags --flags <tsc-flags.txt>
"""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

from belt import decoded, findings, tsconfig, typed_std, types_lint

TASK = "lint:tsc-flags"
SECTION = "### Type Checking"
ADJUDICATED = re.compile(r"# adjudicated: ([a-zA-Z]*) ")


class Args(argparse.Namespace):
    """The parsed command line, typed."""

    flags: Path


def ruled(path: Path) -> set[str]:
    """Read what the org has ruled on.

    Returns:
        Each flag the file passes, and each `--<name>` it adjudicates.

    """
    text = decoded.load_text(path.read_bytes())
    passed = {word for word in types_lint.flag_words(text) if word.startswith("--")}
    names = (typed_std.required(found, 1) for found in ADJUDICATED.finditer(text))
    return passed | {f"--{name}" for name in names}


def booleans(help_text: str) -> set[str]:
    """Pick the type-checking booleans out of `tsc --all`.

    Returns:
        Each `--<name>` in the "Type Checking" section whose type is
        boolean.

    """
    _, _, after = help_text.partition(f"\n{SECTION}\n")
    section, _, _ = after.partition("\n### ")
    # Each option is a block from its `--<name>` line to the next one's.
    return {
        f"--{block.split()[0].removesuffix(',')}"
        for block in section.split("\n--")[1:]
        if "\ntype: boolean" in block
    }


def main(argv: list[str]) -> int:
    """Rule every type-checking boolean the pinned tsc has.

    Returns:
        0 when each is passed or adjudicated; 1 on a finding.

    """
    parser = argparse.ArgumentParser(
        prog="belt tsc-flags",
        description="every type-checking option of the pinned tsc is ruled",
    )
    parser.add_argument("--flags", type=Path, required=True)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )

    if not tsconfig.installed():
        return 1
    version = subprocess.run(
        ["tsc", "--version"],  # pragma: no mutate -- tsc reads its options in any case
        capture_output=True,
        text=True,
        check=True,
    ).stdout.replace("\n", "")
    have = subprocess.run(
        ["tsc", "--all"],  # pragma: no mutate -- tsc reads its options in any case
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    unruled = sorted(booleans(have) - ruled(args.flags))
    if unruled:
        findings.finding(
            "",
            f"{version} has type-checking options the org has not ruled on:",
            [
                *unruled,
                (
                    "pass it in mise/tsc-flags.txt, or add an '# adjudicated:' "
                    "line saying why not"
                ),
            ],
        )
        return 1
    print(f"{TASK}: every type-checking option of {version} is passed or ruled")
    return 0
