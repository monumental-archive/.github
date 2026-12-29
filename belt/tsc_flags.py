"""Read the org's tsc flags, and the checks the pinned compiler has (#445).

TypeScript cannot express its checks as a group minus exclusions: every
dial outside `--strict` is named one at a time in `mise/tsc-flags.txt`.
So every boolean in the "Type Checking" section of the pinned compiler's
own `tsc --all` must be passed there as a flag, or ruled in an
`# adjudicated: <name> — <why>` line. `ruled` reads the file and
`booleans` the compiler's account. Both sides are the canon's own, so
what compares them is a row of the canon's tests,
tests/repo/test_tsc_flags.py (#3676).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from belt import decoded, typed_std, types_lint

if TYPE_CHECKING:
    from pathlib import Path

SECTION = "### Type Checking"
ADJUDICATED = re.compile(r"# adjudicated: ([a-zA-Z]*) ")


def ruled(path: Path) -> set[str]:
    """Read what the org has ruled on.

    Returns:
        Each flag the file passes, and each `--<name>` it adjudicates.

    """
    text = decoded.text_file(path)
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
