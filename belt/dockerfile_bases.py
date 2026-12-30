"""The one reader of a Dockerfile's FROM lines (#715, #2191).

Two enforcement points ask the same question of the same text:
`lint:from-digests` in the gate (is every base digest-pinned?) and
build-oci-image.yml's `bases` job on the network-bound build path (does
every base pass `stele verify base`?). A second parser beside the first
is the drift pair the belt's delivery model exists to kill (#445), so
the parse is `bases` here and both callers ask it.

`bases` gives each EXTERNAL base reference, in file order:

  - `FROM scratch` (any case) is not an image and is dropped;
  - a reference naming a build stage this file declares is internal
    and is dropped;
  - `--platform=` is skipped; the reference is the word after it.

A line ends at a newline, as Docker ends one: a CRLF reads as one, and a
carriage return that stands alone is a blank in its line (#3566).
A FROM line is one whose first word, after leading blanks, is `FROM`
in any case, followed by a blank. Stage names (the word after the last
`AS` on a FROM line) are collected from the whole file before any line
is judged, the behaviour lint:from-digests has had since #117. Docker
resolves a stage name backwards only, so a forward reference is an
error BuildKit reports at build time; judging it here would be a second
opinion about someone else's file.

Two refusals, both loud, because either one silently returning nothing
turns BOTH callers vacuously green: a path that cannot be read, and a
FROM line carrying no reference at all. (A line that is the bare word
`FROM` is not a FROM line by the rule above and needs no opinion here:
BuildKit refuses that file before either caller's question arises.)

Usage:
  belt dockerfile-bases DOCKERFILE

Prints one reference per line on stdout and nothing else, so a caller
may read stdout as data. Exit 0, 2 on a refusal or a usage error.
Stdlib only.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from belt import findings

EXIT_REFUSED = 2
# What Docker reads as a blank inside a line (BuildKit's `reWhitespace`).
BLANK = r"[ \t\v\f\r]"
FROM_LINE = re.compile(rf"{BLANK}*FROM{BLANK}", re.IGNORECASE)
# Greedy: the last ` AS <name>` on the line names its stage.
STAGE = re.compile(rf".*{BLANK}[Aa][Ss]{BLANK}+([A-Za-z0-9_.-]+)")
PLATFORM = "--platform="


def words(line: str) -> list[str]:
    """Split a line on the blanks a FROM line is recognised by.

    Returns:
        The line's words, none empty.

    """
    return [word for word in re.split(rf"{BLANK}+", line) if word]


def bases(path: str) -> list[str]:
    """Read the external base references a Dockerfile instantiates.

    Returns:
        Each external reference, in file order.

    Raises:
        findings.RefusedError: the path cannot be read, or a FROM line
            names no image; EXIT_REFUSED.

    """
    try:
        source = Path(path).read_bytes()
    except OSError:
        raise findings.RefusedError(
            f"{path} is not readable — a missing Dockerfile is a refusal,"
            " never an empty base list",
            status=EXIT_REFUSED,
        ) from None
    text = source.decode(errors="surrogateescape").replace("\r\n", "\n")
    lines = [line for line in text.split("\n") if FROM_LINE.match(line)]
    stages = {found.group(1) for line in lines if (found := STAGE.match(line))}
    refs: list[str] = []
    for line in lines:
        said = words(line)[1:]
        if said and said[0].startswith(PLATFORM):
            said = said[1:]
        if not said:
            raise findings.RefusedError(
                f"{path}: a FROM line names no image: {line}", status=EXIT_REFUSED
            )
        ref = said[0]
        if ref.lower() == "scratch" or ref in stages:
            continue
        refs.append(ref)
    return refs


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    dockerfile: str


def main(argv: list[str]) -> int:
    """Print the external bases of one Dockerfile, one per line.

    A refusal ends the command at the launcher, with EXIT_REFUSED.

    Returns:
        0; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt dockerfile-bases",
        description="Print the external base references a Dockerfile names",
    )
    parser.add_argument("dockerfile", metavar="DOCKERFILE")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    for ref in bases(args.dockerfile):
        print(ref, flush=True)
    return 0
