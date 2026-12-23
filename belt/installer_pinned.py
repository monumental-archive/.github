"""lint:installer-pinned: every mise-action step pins mise's own version.

Found the expensive way (v0.18.2 darwin leg): every tool was pinned and
every `uses:` SHA-pinned, but the tool that installs them floated. The
task's comment in mise/config.toml has the history (#117); this is its
logic (#1911).

Per file, two counts of non-comment lines: the `jdx/mise-action@` steps
and the `version: YYYY.N.N` pins. A file with more steps than pins is
red, named with both counts; a file with no step is not judged.

Usage:
  belt installer-pinned

The files are the tracked workflows and action definitions
(belt/selections.py's `actions`): a composite action's install runs in
the calling job, so its mise is the job's (#2970). With none, the
command says it skipped. Each is read as UTF-8, strictly. Exit 0 with
one line, 1 with every short file named, 2 on a usage or read error,
the refusal naming the file. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from belt import decoded, findings, selections
from belt.skipped import skipped

EXIT_ERROR = 2
# grep's [[:space:]] within one line. load_text reads a CRLF or a lone CR
# as a newline, so a line holds no CR.
SPACE = r"[ \t\r\f\v]"
STEP = re.compile(rf"^[^#]*uses:{SPACE}*jdx/mise-action@")
PIN = re.compile(rf"^[^#]*version:{SPACE}*[0-9]{{4}}\.[0-9]+\.[0-9]+")


def shortfall(text: str) -> tuple[int, int] | None:
    """Count one file's mise-action steps and its version pins.

    Returns:
        (steps, pins) when it has a step and fewer pins than steps;
        None when it is not judged or holds.

    """
    lines = text.split("\n")
    steps = sum(1 for line in lines if STEP.search(line))
    pins = sum(1 for line in lines if PIN.search(line))
    if steps == 0 or steps <= pins:
        return None
    return steps, pins


def main(argv: list[str]) -> int:
    """Judge every tracked workflow and action.

    Returns:
        0 when every step is pinned, or there is no file to judge;
        argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: a file that cannot be read (status
            EXIT_ERROR, naming it), or files short of pins, each named
            with its counts.

    """
    parser = argparse.ArgumentParser(
        prog="belt installer-pinned",
        description="Judge every tracked workflow and action",
    )
    parser.parse_args(argv)
    files = selections.selected("actions")
    if not files:
        return skipped("no workflows or actions")
    bad = ""
    for name in files:
        try:
            text = decoded.load_text(Path(name).read_bytes())
        except (OSError, decoded.UndecodableError) as err:
            raise findings.RefusedError(
                str(err), subject=name, status=EXIT_ERROR
            ) from err
        short = shortfall(text)
        if short is not None:
            bad += f" {name}({short[0]} steps, {short[1]} version pins)"
    if bad:
        raise findings.RefusedError(
            f"mise-action without a mise version pin:{bad}",
            [
                "the installer is a build input — an unpinned mise delivers",
                "same-day releases straight into attested builds (v0.18.2 darwin leg)",
            ],
        )
    print("lint:installer-pinned: ok")
    return 0
