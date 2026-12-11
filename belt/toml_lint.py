"""lint:toml: taplo's format check and lint, at the org's format (#691).

The task's comment in mise/config.toml has the rule; this is its logic
(#2191). Reads the tracked TOML files outside vendor/ (belt/tracked.py,
#1986), skips clean, by name, where there is none, and judges them in
three checks at the delivered config, `mise/taplo-org.toml` in the
package's own tree, each run whatever the others found:

1. A tracked `taplo.toml` or `.taplo.toml`, at any depth, is refused.
   `--config` replaces a discovered file rather than merging with it,
   so a repo copy changes nothing and reads as if it did.
2. `taplo fmt --check --diff`; a difference is one finding naming
   fix:toml.
3. `taplo lint` at the same config, which `fmt` does not do: a
   duplicate key formats clean. Its status is the command's.

Usage:
  belt toml-lint

Every finding is said before the run goes red once (#2500). Exit 0
with one line naming the count; otherwise 1 after the findings, taplo
lint's in its own words.
"""

import argparse

from belt import findings, tool_run
from belt.skipped import skipped
from belt.tracked import tracked
from belt.tree import MISE

NAME = "lint:toml"
EXIT_RED = 1
# The TOML judged: every tracked file, a vendored tree left out.
TOML = (":!vendor/**", "*.toml")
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
    files = tracked(*TOML)
    if not files:
        return skipped("no TOML tracked")
    config = str(MISE / "taplo-org.toml")
    red = False  # pragma: no mutate -- None is falsy as False is; every read is a truth test
    local = tracked(*LOCAL)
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
        red = True
    fmt = ["taplo", "fmt", "--config", config, "--check", "--diff"]
    if tool_run.over(fmt, files) != 0:
        findings.finding("", "formatting differs from the org's — run fix:toml")
        red = True
    if tool_run.over(["taplo", "lint", "--config", config], files) != 0:
        red = True
    if red:
        return EXIT_RED
    print(f"{NAME}: {len(files)} file(s) checked")
    return 0
