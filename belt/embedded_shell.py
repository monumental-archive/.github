"""Format-check the shell embedded in `run:` blocks, and format it (#82).

shfmt cannot see inside YAML: `git ls-files -z | xargs -0 shfmt --find`
returns zero workflow files, so 2584 lines of shell in `run:` blocks were
never formatted by anything. That is where the 268-character lines came
from. Each value is handed to shfmt on its standard input. Nothing
moves, which matters, because moving shell OUT of YAML would hide it from
arbitre, whose github-env and template-injection rules read `run:`
content and cannot follow a script call.

shellcheck reads the same values in lint:actions, through arbitre, which
runs it on a workflow and an action alike (#3538). A `disable=`
directive, which shellcheck obeys and says nothing of, is refused here:
it cannot go stale loudly (#2365).

The values are read by belt/run_values.py, the one reader of `run:`
values, and this file holds no YAML grammar.

Deterministic and offline: shfmt reads only the bytes handed to it.

One command for two tasks (#2706): `lint:shell-embedded` (no option)
and `fix:shell-embedded` (`--write`), over the action files
(belt/selections.py), tracked only. With none, the task says it skipped
(#2765).
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, selections, workflow_command
from belt.run_values import FOLDED, LITERAL, Run, linted, place, script
from belt.shell import DISABLE, SHFMT, disables
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Callable


def shfmt(source: str) -> str | None:
    """Format one script with the belt's shfmt flags.

    Returns:
        The formatted script, or None when shfmt cannot parse it.

    Raises:
        UndecodableError: what shfmt wrote is not UTF-8.

    """
    r = subprocess.run(
        [*SHFMT, "-"],
        # Any line ahead keeps a value's own shebang off line 1, so shfmt
        # parses bash, its default, as GitHub runs it.
        input=f"#!/usr/bin/env bash\n{source}".encode(),  # pragma: no mutate -- any line does
        capture_output=True,
    )
    if r.returncode != 0:
        return None
    try:
        written = decoded.load_text(r.stdout)
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(f"what shfmt wrote is {err}") from None
    return written.partition("\n")[2]  # drop the shebang we added


def rewrite(path: Path) -> int:
    """Format every literal `run:` block in place, preserving its indentation.

    The parser locates each block (#1846): its body starts on the line
    after the header yq reports and runs for as many lines as the value
    has before its trailing line breaks, and the indent kept is the one
    the body's first non-blank line carries ahead of its text. Every
    other byte of the file is left as it was. A single-line value is
    fixed by hand, and a folded one is not formatted.

    Returns:
        The number of blocks rewritten.

    Raises:
        UndecodableError: what shfmt wrote of a block is not UTF-8; the
            subject is the file.

    """
    # The values first: `linted` refuses a file that does not read, by name.
    found = list(linted(path))
    lines = decoded.text_file(path).split("\n")
    try:
        changed, lines = rewritten(lines, found, shfmt)
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=str(path)) from None
    if changed:
        path.write_text("\n".join(lines))
    return changed


def rewritten(
    lines: list[str], found: list[Run], formatter: Callable[[str], str | None]
) -> tuple[int, list[str]]:
    """Put each literal block's formatted script where the block is.

    `found` are the values linted, as `linted()` yields them; `formatter`
    answers a script's formatted text, or None when it cannot parse it.

    Returns:
        The number of blocks rewritten, and the file's lines after.

    """
    lines = list(lines)
    changed = 0
    # From the last block up, so a rewrite never moves a block not yet read.
    for run in reversed(found):
        if run.style != LITERAL:
            continue
        formatted = formatter(run.source)
        if formatted is None or formatted == run.source:
            continue
        text = run.source.split("\n")[:-1]
        start, stop = run.line, run.line + len(text)
        first = next(i for i, x in enumerate(text) if x.strip())
        held = lines[start + first]
        if not held.endswith(text[first]):
            continue  # not where the parser says: leave it to the lint
        pad = len(held) - len(text[first])
        lines[start:stop] = [
            (" " * pad + x) if x.strip() else "" for x in formatted.split("\n")[:-1]
        ]
        changed += 1
    return changed, lines


def unformatted(path: Path, run: Run) -> str | None:
    """Say how a value shfmt would change is wrong, and where.

    A literal block is rewritten by fix:shell-embedded, which its
    finding names; a single-line value cannot be, so its finding
    carries shfmt's text to copy by hand.
    A folded block is not format-checked: its lines are joined before
    bash sees them, so the file's lines are not the script's.

    Returns:
        The finding, or None.

    """
    if run.style == FOLDED:
        return None
    formatted = shfmt(run.source)
    if formatted is None or formatted == run.source:
        return None
    if run.style == LITERAL:
        return (
            f"{path}:{run.line + 1}: run: block is not shfmt-formatted"
            " — run fix:shell-embedded"
        )
    return (
        f"{path}:{run.line}: run: value is not shfmt-formatted, and only a "
        f"literal block is rewritten — shfmt writes it as: {formatted.rstrip()}"
    )


def check(path: Path) -> list[str]:
    """Judge one file's `run:` values.

    Returns:
        One human-readable line per finding.

    """
    out: list[str] = []
    for run in linted(path):
        src = script(run.text)
        out += [
            f"{path}:{place(run, line - 1)}: {DISABLE}"
            for line in disables(src.encode(), "run.bash")
        ]
        finding = unformatted(path, run)
        if finding:
            out.append(finding)
    return out


def rewrite_all(files: list[str]) -> int:
    """Format every literal `run:` block in files, in place.

    A file yq cannot parse is `run_values.runs`' refusal, on the file: it
    is never read as empty.

    Returns:
        The process exit status.

    """
    total = sum(rewrite(Path(f)) for f in files)
    workflow_command.say(f"embedded-shell: reformatted {total} run: block(s)")
    return 0


def lint_all(files: list[str]) -> int:
    """Judge every `run:` value in the files.

    A file yq cannot parse is refused by name, never read as empty, and
    stops only its own checking (#2500).

    Returns:
        The process exit status.

    """
    red: list[str] = []
    for f in files:
        try:
            red += check(Path(f))
        except decoded.UndecodableError as err:
            red.append(f"{f}: {err}")
    for line in red:
        findings.finding("", line)
    if red:
        findings.finding(
            "",
            f"{len(red)} finding(s) in `run:` values — "
            "the same bar the belt applies to standalone scripts",
        )
        return 1
    workflow_command.say("embedded-shell: every run: value is shfmt-clean")
    return 0


class Args(argparse.Namespace):
    """The arguments, typed as the parser declares them."""

    write: bool


def main(argv: list[str]) -> int:
    """Lint the tracked action files' `run:` values, or format their blocks.

    Returns:
        The process exit status.

    """
    ap = argparse.ArgumentParser(
        prog="belt embedded-shell", description=__doc__.splitlines()[0]
    )
    ap.add_argument("--write", action="store_true", help="format blocks in place")
    args = ap.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    files = selections.selected("actions")
    if not files:
        return skipped("no workflows or actions")
    return rewrite_all(files) if args.write else lint_all(files)
