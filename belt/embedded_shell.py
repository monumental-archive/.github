"""Lint and format-check the shell embedded in `run:` blocks (#82).

The gap this closes, measured rather than assumed:

  - shfmt cannot see inside YAML. `org_tracked | xargs -0 shfmt --find`
    returns zero workflow files, so 2584 lines of shell in `run:` blocks
    were never formatted by anything. That is where the 268-character
    lines came from.
  - actionlint delegates `run:` blocks to shellcheck, but ONLY for
    workflows. Pointed at a composite action it tries to parse it as a
    workflow and fails on a missing `jobs:` key, so 152 lines of shell in
    .github/actions/*/action.yml were checked by nothing at all.

The technique is actionlint's own (rule_shellcheck.go): hand each
block to the real tool on its standard input. Nothing moves —
which matters, because moving shell OUT of YAML would hide it from
zizmor, whose github-env and template-injection audits read `run:`
content and cannot follow a script call.

The values are read by belt/run_values.py, the one reader of `run:`
values, and this file holds no YAML grammar.

Deterministic and offline: shfmt and shellcheck both read only the bytes
handed to them.

One command for two tasks (#2706): `lint:shell-embedded` (no option)
and `fix:shell-embedded` (`--write`), over the action files
(belt/selections.py), tracked only. With none, the task says it skipped
(#2765).
"""

from __future__ import annotations

import argparse
import contextlib
import re
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, selections
from belt.run_values import FOLDED, LITERAL, Run, place, runs, script
from belt.shell import DISABLE, ORG_RCFILE, SHFMT, disables
from belt.skipped import skipped
from belt.tree import ROOT
from belt.typed_std import required

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator

# How each value is linted (#1396, #1846), by its style. A literal block
# and a single-line value are the script bash runs, line for line, so
# shfmt and shellcheck both read them. A folded block has its lines
# joined before bash sees it: shellcheck reads the FOLDED text, and
# shfmt does not apply, because the file's lines are not the script's
# lines.
FOLDED_NOTE = (
    "folded block: shellcheck read the text bash receives; shfmt does not apply"
)

# The exclusion list is actionlint's, verbatim from its rule_shellcheck.go,
# because this runs the same code through the same tool and must agree with
# it. Its reasons, preserved rather than re-derived:
#   SC1091  file not found — scripts are for the CI environment
#   SC2153  same as SC2154
#   SC2154  referenced but not assigned — a run: block legitimately reads
#           variables the step's env: supplies
#   SC2194 / SC2050 / SC2157 / SC2043
#           the word/expression is constant — an artefact of ${{ }} being
#           substituted before the shell ever sees it
# Diverging here would mean the belt reporting findings on `run:` blocks
# that lint:actions calls clean, on the same lines.
SHELLCHECK_EXCLUDE = "SC1091,SC2194,SC2050,SC2153,SC2154,SC2157,SC2043"
# gcc format is <file>:<line>:<col>: <level>: <message> — five fields, so a
# usable record has at least four after one split-limited partition.
GCC_FIELDS = 4

# A step that sources the canon tree (`. .org-canon/mise/…`, #1660). The
# runner has `.org-canon` (the canon action links it); a laptop does not,
# so shellcheck is told where it is (#1715). And SC1091, the one finding
# that would say a source was not followed, is excluded above as
# actionlint excludes it, so a source the canon does not hold is
# refused here by name.
CANON_SOURCE_RE = re.compile(r"""^\s*(?:\.|source)\s+["']?\.org-canon/([^"'\s;]+)""")


@contextlib.contextmanager
def canon_source_path() -> Generator[Path]:
    """Make a directory of this run's own holding `.org-canon`.

    Shellcheck resolves `. .org-canon/<path>` against `--source-path`,
    so a laptop, which has no `.org-canon`, follows the same file the
    runner does. Nothing is written in the working tree, and the
    directory goes when the run does.

    Yields:
        The directory to pass as `--source-path`.

    """
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / ".org-canon").symlink_to(ROOT)
        yield Path(tmp)


def unfollowed(path: Path, run: Run, text: str) -> list[str]:
    """Refuse a step that sources a canon file the canon does not hold.

    Returns:
        One line per such source: the file, its line and the path.

    """
    out: list[str] = []
    for offset, line in enumerate(text.splitlines()):
        found = CANON_SOURCE_RE.match(line)
        sourced = required(found, 1) if found else None
        if sourced and not (ROOT / sourced).is_file():
            out.append(
                f"{path}:{place(run, offset)}: sources .org-canon/{sourced}, which"
                f" the canon tree ({ROOT}) does not hold: shellcheck cannot"
                " follow it, and SC1091 is not shown (#1715)"
            )
    return out


def shell_family(run: Run) -> bool:
    """Say whether a value runs under bash or sh, as actionlint reads it.

    actionlint's `runShellcheck` (rule_shellcheck.go) lints a value whose
    shell is `bash` or `sh`, or a command line starting with either, and
    skips every other: `pwsh`, `zsh` and `dash` are not bash (#2465).

    Returns:
        True for the values shfmt and shellcheck read.

    """
    return run.shell in {"bash", "sh"} or run.shell.startswith(("bash ", "sh "))


def linted(path: Path) -> Iterator[Run]:
    """Yield every value shellcheck reads: bash or sh, and not an alias.

    An alias's text is its anchor's, linted where the anchor is, so it
    adds no second finding.

    Yields:
        One Run per value linted.

    """
    for run in runs(path):
        if shell_family(run) and not run.alias:
            yield run


def shfmt(source: str) -> str | None:
    """Format one script with the belt's shfmt flags.

    Returns:
        The formatted script, or None when shfmt cannot parse it.

    """
    r = subprocess.run(
        [*SHFMT, "-"],
        # Any line ahead keeps a value's own shebang off line 1, so shfmt
        # parses bash, its default, as GitHub runs it.
        input="#!/usr/bin/env bash\n" + source,  # pragma: no mutate -- any line does
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return None
    return r.stdout.partition("\n")[2]  # drop the shebang we added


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

    """
    # The values first: `runs` refuses a file that does not read, by name.
    found = list(linted(path))
    lines = decoded.load_text(path.read_bytes()).split("\n")
    changed, lines = rewritten(lines, found, shfmt)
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


def mapped(gcc: str, path: Path, run: Run) -> list[str]:
    """Map shellcheck's gcc-format output back onto the YAML file.

    A literal block's findings land on their own lines, a single-line
    value's on its line. A folded block's lines are not the script's
    lines, so its findings land on the block's first line, and the first
    of them says why, once.

    Returns:
        One line per finding.

    """
    out: list[str] = []
    for line in gcc.splitlines():
        # gcc format is <file>:<line>:<col>: <level>: <msg>
        parts = line.split(":", 3)
        if len(parts) < GCC_FIELDS or not parts[1].isdecimal():
            continue
        note = f" [{FOLDED_NOTE}]" if run.style == FOLDED and not out else ""
        # -2: the shebang this wrapper added, and line 1 is offset 0.
        at = place(run, int(parts[1]) - 2)
        out.append(f"{path}:{at}:{parts[3].strip()}{note}")
    return out


def unformatted(path: Path, run: Run) -> str | None:
    """Say how a value shfmt would change is wrong, and where.

    A literal block is rewritten by fix:shell-embedded, which its
    finding names; a single-line value cannot be, so its finding
    carries shfmt's text to copy by hand.
    A folded block is not format-checked.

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


def check(path: Path, source_path: Path) -> list[str]:
    """Run shfmt and shellcheck over one file's `run:` values.

    `source_path` is where shellcheck finds `.org-canon` (#1715).

    Returns:
        One human-readable line per finding.

    """
    out: list[str] = []
    for run in linted(path):
        src = script(run.text)
        out += unfollowed(path, run, src)
        out += [
            f"{path}:{place(run, line - 1)}: {DISABLE}"
            for line in disables(src.encode(), "run.bash")
        ]
        finding = unformatted(path, run)
        if finding:
            out.append(finding)
        r = subprocess.run(
            [
                "shellcheck",
                f"--rcfile={ORG_RCFILE}",
                f"--source-path={source_path}",
                "--exclude",
                SHELLCHECK_EXCLUDE,
                "--format=gcc",
                "-",
            ],
            # The shebang is what makes shellcheck read the dialect GitHub
            # runs `run:` values under by default: bash.
            input="#!/usr/bin/env bash\n" + src,
            capture_output=True,
            text=True,
        )
        out += mapped(r.stdout, path, run)
    return out


def rewrite_all(files: list[str]) -> int:
    """Format every literal `run:` block in files, in place.

    Returns:
        The process exit status.

    Raises:
        findings.RefusedError: yq cannot parse a file, by name: it is
            never read as empty.

    """
    try:
        total = sum(rewrite(Path(f)) for f in files)
    except ValueError as err:
        raise findings.RefusedError(str(err)) from err
    print(f"embedded-shell: reformatted {total} run: block(s)")
    return 0


def lint_all(files: list[str]) -> int:
    """Run shfmt and shellcheck over every `run:` value in the files.

    A file yq cannot parse is refused by name, never read as empty, and
    stops only its own checking (#2500).

    Returns:
        The process exit status.

    """
    red: list[str] = []
    with canon_source_path() as source_path:
        for f in files:
            try:
                red += check(Path(f), source_path)
            except ValueError as err:
                red.append(str(err))
    for line in red:
        findings.finding("", line)
    if red:
        findings.finding(
            "",
            f"{len(red)} finding(s) in `run:` values — "
            "the same bar the belt applies to standalone scripts",
        )
        return 1
    print("embedded-shell: every run: value is shfmt-clean and shellcheck-clean")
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
