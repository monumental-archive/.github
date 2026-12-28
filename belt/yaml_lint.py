"""lint:yaml: yamllint's full rule inventory over the hand-written YAML.

The task's file has the rule; this is its body
(#2706). Judges the hand-written YAML (`YAML`, below) in two checks,
the second run whatever the first found:

1. yamllint at the delivered config, `mise/yamllint.yaml` in the
   package's own tree, warnings red (`--strict`).
2. A file opens with its document start, its header comment on the
   lines below (#3464). A comment above `---` is valid YAML, outside
   every document, and yamllint has no rule against it, but mise's
   reader of workflow files refuses it ("Input contains stream-level
   comments outside the document"). A file that does not open so is a
   finding naming fix:yaml.

None tracked is the task's skip.

Usage:
  belt yaml-lint

Exit 0 on a skip; otherwise yamllint's own status, its report its own
words, and 1 where only the second check is red, or with no yamllint of
the belt's (belt/pinned.py).
"""

import argparse
from pathlib import Path

from belt import findings, pinned, pnpm_lock, tool_run
from belt.selections import NOT_LOCK_TREES, VENDOR
from belt.skipped import skipped
from belt.tracked import tracked
from belt.tree import MISE

# The YAML a human wrote (#718), which this lint judges and fix:yaml
# writes: every tracked file of either suffix, less a vendored tree and
# what a package manager writes, the trees of `mise lock` and pnpm's
# lockfile at any depth. A lockfile is its manager's serialiser output,
# rewritten whole on every install, so a finding in one cannot be
# cleared: 1,191 of them in one real `pnpm-lock.yaml`, all from pnpm's
# fixed format, which no setting changes (#2361). A lockfile is named
# here only with its writer measured, never for a `*lock*` name.
YAML = (
    VENDOR,
    NOT_LOCK_TREES,
    f":(exclude,glob)**/{pnpm_lock.LOCKFILE}",
    "*.yml",
    "*.yaml",
)
# The line a file opens with.
START = b"---\n"


def main(argv: list[str]) -> int:
    """Lint the tracked YAML.

    Returns:
        0 on a skip, else yamllint's worst status; argparse's 2 on a
        usage error. A file that does not open with its document start
        is a finding, which the launcher reds (#2280).

    """
    argparse.ArgumentParser(
        prog="belt yaml-lint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = tracked(*YAML)
    if not files:
        return skipped("no hand-written YAML tracked")
    yamllint = [pinned.tool("yamllint", "pypi"), "-c", str(MISE / "yamllint.yaml")]
    linted = tool_run.over([*yamllint, "--strict"], files)
    for name in files:
        if not Path(name).read_bytes().startswith(START):
            findings.finding(name, "the first line is not `---` — run fix:yaml")
    return linted
