"""lint:toml: taplo's format check and lint, at the org's format (#691).

The task's comment in mise/config.toml has the rule; this is its logic
(#2191). Reads the tracked TOML files on stdin, NUL-separated
(`org_tracked`, #1986), and judges them in three checks, each run
whatever the others found:

1. A tracked `taplo.toml` or `.taplo.toml`, at any depth, is refused.
   `--config` replaces a discovered file rather than merging with it,
   so a repo copy changes nothing and reads as if it did.
2. `taplo fmt --check --diff` at the delivered config; a difference is
   one finding naming fix:toml.
3. `taplo lint` at the same config, which `fmt` does not do: a
   duplicate key formats clean. Its status is the command's.

Usage:
  belt toml-lint --config <taplo-org.toml>   (file list on stdin)

Every finding is said before the run goes red once (#2500). Exit 0
with one line naming the count; otherwise 1 after the findings, taplo
lint's in its own words.
"""

import argparse
import shutil
import subprocess

from belt import findings
from belt.tracked import stdin_paths, tracked

# The belt's taplo, as PATH answers it; read as the command by the job
# install law (tests/release/test_job_installs.py).
TAPLO = shutil.which("taplo") or "taplo"
NAME = "lint:toml"
EXIT_RED = 1
# Every name taplo discovers on its own, at the top and below it.
LOCAL = ("taplo.toml", "*/taplo.toml", ".taplo.toml", "*/.taplo.toml")


def main(argv: list[str]) -> int:
    """Judge the tracked TOML files piped in.

    Returns:
        0: formatted and lint-clean. 1: a repo-local config, a format
        difference, or taplo lint red, after every one of them is said.

    """
    parser = argparse.ArgumentParser(
        prog="belt toml-lint", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--config", required=True, help="the delivered taplo config")
    config: str = parser.parse_args(argv).config
    files = stdin_paths()
    red = False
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
    fmt = [TAPLO, "fmt", "--config", config, "--check", "--diff", *files]
    if subprocess.run(fmt, check=False).returncode != 0:
        findings.finding("", "formatting differs from the org's — run fix:toml", [])
        red = True
    lint = [TAPLO, "lint", "--config", config, *files]
    if subprocess.run(lint, check=False).returncode != 0:
        red = True
    if red:
        return EXIT_RED
    print(f"{NAME}: {len(files)} file(s) checked")
    return 0
