"""lint:belt-current: this machine's mise against the one CI runs.

The belt keeps every tool at its pin; mise itself moves only on
`mise self-update`. The task's comment in mise/config.toml has the
history (#1686), and the belt's `min_version` is how mise refuses an
older self (#2414). Whether the belt answering is the one this tree
pins is said by every belt task (ORG_BELT_REFUSED, #1988), not here.

The version CI runs is DERIVED from a file already on disk, the canon's
own ci.yml: the first `version:` line after a `jdx/mise-action@` step.
The belt's `min_version` is the one other literal: Renovate moves it
with the workflows', and tests/test_belt_min_version.py holds it to the
version `wanted` reads. This machine's is the first word of
`mise --version`. Older is red, naming the self-update; newer is a
note; the same is one line.

Usage:
  belt belt-current CI_WORKFLOW

Exit 0 when current or newer, 1 on any finding. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from pathlib import Path

from belt import findings

EXIT_RED = 1
STEP = re.compile(r"uses: jdx/mise-action@")
# awk's /^[[:space:]]+version:/, within one line.
PIN = re.compile(r"^[ \t\r\f\v]+version:")
PART = re.compile(r"(\d+)")


def wanted(text: str) -> str:
    """Read the mise version CI runs from ci.yml's text.

    Returns:
        The second word of the first `version:` line after a
        mise-action step; empty when there is none.

    """
    seen = False
    for line in text.split("\n"):
        seen = seen or STEP.search(line) is not None
        if seen and PIN.search(line):
            words = line.split()
            return words[1] if len(words) > 1 else ""
    return ""


def running() -> str:
    """Read this machine's mise version.

    Returns:
        The first word of `mise --version`'s first line; empty when no
        mise answers.

    """
    mise = shutil.which("mise")
    if mise is None:
        return ""
    done = subprocess.run(
        [mise, "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    lines = done.stdout.splitlines()
    if done.returncode != 0 or not lines:
        return ""
    words = lines[0].split(" ")
    return words[0]


def key(version: str) -> list[tuple[int, str]]:
    """Order a version as `sort -V` does: digit runs as numbers.

    Returns:
        The version's parts, each a run of digits or of other text.

    """
    return [
        (int(part), "") if part.isdigit() else (-1, part)
        for part in map(str, PART.split(version))
        if part
    ]


class Args(argparse.Namespace):
    """The command's argument, typed as parsed."""

    ci: str


def main(argv: list[str]) -> int:
    """Compare this machine's mise with the one ci.yml pins.

    Returns:
        0 when this mise is CI's or newer, EXIT_RED otherwise.

    """
    parser = argparse.ArgumentParser(
        prog="belt belt-current",
        description="Compare this machine's mise with the one CI runs",
    )
    parser.add_argument("ci", metavar="CI_WORKFLOW")
    args = parser.parse_args(argv, namespace=Args())
    ci = Path(args.ci)
    if not ci.is_file():
        findings.finding(
            "",
            f"{ci} is missing, so the mise version CI runs cannot",
            ["be read. The belt's canon tree is incomplete."],
        )
        return EXIT_RED
    want = wanted(ci.read_text(encoding="utf-8"))
    if not want:
        findings.finding(
            "",
            f"no mise-action version pin found in {ci}",
            ["(lint:installer-pinned requires one), so there is nothing to compare."],
        )
        return EXIT_RED
    have = running()
    if not have:
        findings.finding("", "could not read this machine's mise version")
        return EXIT_RED
    if have != want and key(have) < key(want):
        findings.finding(
            "",
            f"this machine runs mise {have}; CI runs {want}.",
            [
                "mise keeps the tools current and never updates itself, and an older",
                "mise reads the lockfile and the registry differently. Run:",
                f"  mise self-update {want}",
            ],
        )
        return EXIT_RED
    if have != want:
        print(f"belt-current: note — mise {have} here is newer than CI's {want}")
    print(f"lint:belt-current: mise {have}; CI runs {want}")
    return 0
