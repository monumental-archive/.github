"""tsconfig_dials's helpers, shared by both suites (#2706).

tests/unit/test_tsconfig_dials.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

import json
from typing import TYPE_CHECKING

from belt import launcher, tsconfig_dials
from belt.tree import MISE

if TYPE_CHECKING:
    from pathlib import Path


FLAGS_FILE = MISE / "tsc-flags.txt"
TASK = "lint:tsconfig-dials"


# One resolved config, as tsc printed it, judged.
def judged(doc: object, flags_file: Path = FLAGS_FILE) -> int:
    """Judge one document as `main` judges each config it resolves.

    Returns:
        The status; None judges a truncated document.

    """
    document = json.dumps(doc).encode() if doc is not None else b"{"
    return launcher.ended(
        lambda: tsconfig_dials.check(flags_file, "tsconfig.json", document)
    )


# The command: every tracked project, resolved and judged (#2191).
def passed() -> str:
    """Word the line a project at the org's level passes with.

    Returns:
        The line for the root tsconfig.json, counting the delivered dials.

    """
    required, _unreadable = tsconfig_dials.dials(FLAGS_FILE)
    return (
        f"tsconfig-dials: tsconfig.json: {len(required)} dial(s) at the org's level\n"
    )


def command() -> int:
    """Run the command as the task file does.

    Returns:
        Its status.

    """
    return launcher.ended(lambda: tsconfig_dials.main([]))
