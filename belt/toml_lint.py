"""lint:toml: taplo's format check and lint, at the org's format (#691).

The task's file has the rule; this is its logic (#2191). Reads the
tracked TOML files (belt/tracked.py, #1986) outside vendor/ and
`.mise/locks/`, where `mise lock` writes a `pipx:` tool's
`pyproject.toml` under a digest a rewrite would break (#3618). Skips
clean, by name, where there is none, and judges them in three checks at
the delivered config, `mise/taplo-org.toml` in the package's own tree,
each run whatever the others found:

1. A tracked `taplo.toml` or `.taplo.toml`, at any depth, is refused.
   `--config` replaces a discovered file rather than merging with it,
   so a repo copy changes nothing and reads as if it did.
2. `taplo fmt --check --diff`; a difference is one finding naming
   fix:toml.
3. `taplo lint` at the same config, which `fmt` does not do: a
   duplicate key formats clean.

Usage:
  belt toml-lint

Every finding is said before the run goes red once (#2500). Exit 0
with one line naming the count; otherwise 1 after the findings, taplo
lint's in its own words.
"""

import argparse

from belt import findings, tool_run, tracked, workflow_command
from belt.selections import NOT_LOCK_TREES, VENDOR
from belt.skipped import skipped
from belt.tree import MISE

NAME = "lint:toml"
EXIT_RED = 1
# The TOML judged: every tracked file, a vendored tree and mise's lock
# trees left out.
TOML = (VENDOR, NOT_LOCK_TREES, "*.toml")
# Every name taplo discovers on its own, at the top and below it.
LOCAL = ("taplo.toml", "*/taplo.toml", ".taplo.toml", "*/.taplo.toml")


def main(argv: list[str]) -> int:
    """Judge the tracked TOML files.

    Returns:
        0: formatted and lint-clean. 1: a repo-local config, a format
        difference, or taplo lint red, after every one of them is said.

    """
    parser = argparse.ArgumentParser(
        prog="belt toml-lint", description=__doc__.splitlines()[0]
    )
    parser.parse_args(argv)
    files = tracked.files(*TOML)
    if not files:
        return skipped("no TOML tracked")
    config = str(MISE / "taplo-org.toml")
    before = findings.written()
    local = tracked.tracked(*LOCAL)
    if local:
        findings.finding(
            "",
            "the belt delivers the org TOML format; a repo must not track its own",
            [
                *(f"tracked: {path}" for path in local),
                (
                    "git rm --cached it: --config replaces it, so it changes"
                    " nothing and reads as if it did"
                ),
                (
                    "its exclude globs steer taplo's walker, which the belt never"
                    " uses — the file list is git's"
                ),
            ],
        )
    fmt = ["taplo", "fmt", "--config", config, "--check", "--diff"]
    if tool_run.over(fmt, files) != 0:
        findings.finding("", "formatting differs from the org's — run fix:toml")
    linted = tool_run.over(["taplo", "lint", "--config", config], files)
    if linted != 0 or findings.written() > before:
        return EXIT_RED
    workflow_command.say(f"{NAME}: {len(files)} file(s) checked")
    return 0
