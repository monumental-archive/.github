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

The values are read by the parser (#1846): `workflow_yaml.runs()`, on
the belt's pinned yq, so every `run:` value is read however the YAML
spells it, and this file holds no YAML grammar.

Deterministic and offline: shfmt and shellcheck both read only the bytes
handed to them.

One command for six tasks, each its file's one line (#2706), the files
read in process, tracked only: `lint:shell-embedded` (no option) and
`fix:shell-embedded` (`--write`) read the action files
(belt/selections.py); `lint:workflow-shell` and `fix:workflow-shell`
(`--ceiling DEBT`) the action files and the workflow templates;
`lint:task-shell` and `fix:task-shell` (`--task-ceiling DEBT`) every
mise config by name and every file in a task directory, none under
vendor/. With none, the task says so: it skipped, or, for a fixer of a
debt file, it has nothing to fix.
"""

from __future__ import annotations

import argparse
import bisect
import contextlib
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, findings, selections, workflow_yaml
from belt.shell import DISABLE, ORG_RCFILE, SHFMT, disables
from belt.skipped import skipped
from belt.tracked import tracked
from belt.tree import ROOT
from belt.typed_std import required

# How each value is linted (#1396, #1846), by the style yq reports. A
# literal block (`|`, any chomping or indentation indicator, any header
# comment) and a single-line value (plain, single- or double-quoted) are
# the script bash runs, line for line, so shfmt and shellcheck both read
# them. A folded block (`>`) has its lines joined before bash sees it:
# shellcheck reads the FOLDED text, and shfmt does not apply, because
# the file's lines are not the script's lines. Where the value sits —
# anchored, in a flow mapping, under a quoted key — is the parser's
# business, never this file's: it holds no YAML grammar.
LITERAL = "literal"
FOLDED = "folded"
FOLDED_NOTE = (
    "folded block: shellcheck read the text bash receives; shfmt does not apply"
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator, Mapping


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
# gcc format is <file>:<line>:<col>: <level>: <message> — five fields, so a
# usable record has at least four after one split-limited partition.
GCC_FIELDS = 4

SHELLCHECK_EXCLUDE = "SC1091,SC2194,SC2050,SC2153,SC2154,SC2157,SC2043"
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


def unfollowed(path: Path, run: Run, script: str) -> list[str]:
    """Refuse a step that sources a canon file the canon does not hold.

    Returns:
        One line per such source: the file, its line and the path.

    """
    out: list[str] = []
    for offset, line in enumerate(script.splitlines()):
        found = CANON_SOURCE_RE.match(line)
        sourced = required(found, 1) if found else None
        if sourced and not (ROOT / sourced).is_file():
            out.append(
                f"{path}:{place(run, offset)}: sources .org-canon/{sourced}, which"
                f" the canon tree ({ROOT}) does not hold: shellcheck cannot"
                " follow it, and SC1091 is not shown (#1715)"
            )
    return out


class Run(NamedTuple):
    """One `run:` value, as the parser reads it (#1846)."""

    line: int  # 1-based line of the value: a block's header, or the value
    style: str  # yq's: literal, folded, single, double, or '' for plain
    text: str  # what bash receives, folded and chomped
    source: str  # the lines the ceiling counts: the file's, for a folded block
    shell: str  # the step's `shell:`, lowercased, or 'bash'
    name: str | None  # the step's `name:`, or None when it has none
    alias: bool  # the value is `*name`: its anchor's, read there


def counted(line: str) -> bool:
    """Say whether a line counts toward the ceiling.

    Returns:
        True for a line that is neither blank nor a comment.

    """
    text = line.strip()
    return bool(text) and not text.startswith("#")


def script(text: str) -> str:
    """Return a value's text as the script shfmt and shellcheck read.

    Line breaks after the text are YAML layout under every chomping
    indicator, never script to format (#1431): one ends the script.

    Returns:
        The text, ending in exactly one line break.

    """
    return text.rstrip("\n") + "\n"


def folded_lines(lines: list[str], header: int, text: str) -> list[str]:
    """Return a folded block's lines as the file holds them, for the ceiling.

    Folding joins the block's lines, so the text bash receives is no
    count of them, and a ceiling that counted it would be an opt-out by
    punctuation (#1352). The lines are found from the parser's text, not
    from indentation: from the line after the header, each line's content
    is the next piece of that text, until the text is spent or a line is
    not the next piece.

    Returns:
        The block's lines, stripped, blank lines as ''.

    """
    rest = text.strip()
    out: list[str] = []
    for raw in lines[header:]:
        if not rest:
            break
        content = raw.strip()
        if not content:
            out.append("")
            continue
        if not rest.startswith(content):
            break
        rest = rest[len(content) :].lstrip()
        out.append(content)
    return out


def runs(path: Path) -> Iterator[Run]:
    """Yield every `run:` value in a workflow or composite action.

    This is the one reader of `run:` values: shfmt, shellcheck and the
    line ceiling all see the values it finds, and no others. It is
    `workflow_yaml.runs()` (#1846), one record per value, whatever its
    style and wherever it sits. A file that is not UTF-8, or that yq
    cannot parse, is a ValueError naming it, once.

    Yields:
        One Run per non-empty value, whatever its interpreter.

    Raises:
        ValueError: the file does not read; the text names it.

    """
    try:
        lines = decoded.load_text(path.read_bytes()).split("\n")
        values = workflow_yaml.runs(path)
    except ValueError as err:
        if str(err).startswith(f"{path}:"):
            raise
        raise ValueError(f"{path}: {err}") from None
    yield from runs_from(lines, values)


def runs_from(lines: list[str], values: list[workflow_yaml.Run]) -> Iterator[Run]:
    """Read the values yq found in a file's lines into Runs.

    Yields:
        One Run per non-empty value: its source the lines the ceiling
        counts, its shell lowercased, bash when none is named.

    """
    for found in values:
        if not found.text.strip():
            continue
        if found.style == FOLDED and not found.alias:
            source = "\n".join(folded_lines(lines, found.line, found.text)) + "\n"
        else:
            source = script(found.text)
        yield Run(
            line=found.line,
            style=found.style,
            text=found.text,
            source=source,
            shell=found.shell.strip().lower() if found.shell else "bash",
            name=found.name,
            alias=found.alias,
        )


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


def place(run: Run, offset: int) -> int:
    """Put a line of a value's script back on the file's line (#1846).

    A literal block's script line `offset` (0-based) is that many lines
    after its first body line; a folded block's lines are not the
    script's, so every line lands on its first body line; a single-line
    value has one line, the header's.

    Returns:
        The 1-based line in the file.

    """
    if run.style == LITERAL:
        return run.line + 1 + offset
    if run.style == FOLDED:
        return run.line + 1
    return run.line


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


def check(path: Path, *, fmt: bool, lint: bool, source_path: Path) -> list[str]:
    """Run shfmt and shellcheck over one file's `run:` values.

    `source_path` is where shellcheck finds `.org-canon` (#1715).

    Returns:
        One human-readable line per finding.

    """
    out: list[str] = []
    for run in linted(path):
        src = script(run.text)
        if lint:
            out += unfollowed(path, run, src)
            out += [
                f"{path}:{place(run, line - 1)}: {DISABLE}"
                for line in disables(src.encode(), "run.bash")
            ]
        if fmt:
            finding = unformatted(path, run)
            if finding:
                out.append(finding)
        if not lint:
            continue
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


# The ceiling (#1352). A `run:` block holds at most this many lines that
# are neither blank nor a comment. Heredoc bodies count: a config file
# written inline is a file that should be tracked.
CEILING = 15
# One entry per block over the ceiling: file, step name, lines, and a
# `#` note naming the issue that will remove it — tab-separated, read
# with str.split so an empty field is an error rather than a shift.
DEBT_FIELDS = 4
ISSUE_RE = re.compile(r"#\d+")
# The ceiling's own issue. An entry no capability issue names carries it
# with the word `unassigned`; without that word a note naming the
# umbrella would look assigned while nothing is due to remove the block.
UMBRELLA_RE = re.compile(r"(?<!\d)#1352(?!\d)")
SETTLE = "mise run fix:workflow-shell"


class Kind(NamedTuple):
    """Which shell surface a debt file lists: its key, its thing, its umbrella."""

    noun: str  # what an entry's second field names: `step` or `task`
    thing: str  # what the shell is: `block` or `body`
    umbrella: re.Pattern[str]  # the ceiling's own issue, in a note
    umbrella_ref: str  # the same, as a message names it


WORKFLOW = Kind("step", "block", UMBRELLA_RE, "#1352")


def weight(source: str) -> int:
    """Count a block's lines that are neither blank nor a comment.

    Returns:
        The number the ceiling is held against.

    """
    return sum(1 for x in source.splitlines() if counted(x))


class Entry(NamedTuple):
    """One debt-file line naming a block allowed over the ceiling."""

    file: str
    step: str
    lines: int
    lineno: int


def parse_entry(raw: str, lineno: int, kind: Kind | None = None) -> Entry | str:
    """Read one debt line, the file's line `lineno`.

    Returns:
        The entry, or what is wrong.

    """
    kind = kind or WORKFLOW
    fields = raw.split("\t")
    if len(fields) != DEBT_FIELDS or not all(fields):
        return (
            f"an entry is <file>, <{kind.noun} name>, <lines>, `# <issue>`, "
            f"tab-separated — this line has {len(fields)} field(s)"
        )
    file, step, count, note = fields
    # ASCII only: str.isdecimal takes `٣` and the other decimal digits
    # no count spells (#1555 was `²`, which isdigit took and int() refused).
    if not (count.isascii() and count.isdecimal()) or int(count) <= CEILING:
        return f"'{count}' is not a line count over the {CEILING}-line ceiling"
    if not note.startswith("#") or not ISSUE_RE.search(note):
        return (
            "the note is a `#` comment naming the issue that will remove the "
            f"{kind.thing}"
        )
    if kind.umbrella.search(note) and "unassigned" not in note:
        return (
            f"a note naming {kind.umbrella_ref} says `unassigned`: name the issue "
            f"that removes the {kind.thing}, or mark it unassigned"
        )
    return Entry(file, step, int(count), lineno)


def read_debt(path: Path, kind: Kind | None = None) -> tuple[list[Entry], list[str]]:
    """Parse the debt file; a missing file is an empty debt.

    Returns:
        The entries, and one finding per line that is not a valid entry.

    """
    kind = kind or WORKFLOW
    if not path.is_file():
        return [], []
    entries: list[Entry] = []
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    text = decoded.load_text(path.read_bytes())
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.startswith("#"):
            continue
        entry = parse_entry(raw, n, kind)
        if isinstance(entry, str):
            errors.append(f"{path}:{n}: {entry}")
        elif (entry.file, entry.step) in seen:
            errors.append(
                f"{path}:{n}: {kind.noun} '{entry.step}' in {entry.file} "
                "is listed twice"
            )
        else:
            seen.add((entry.file, entry.step))
            entries.append(entry)
    return entries, errors


class Verdict(NamedTuple):
    """What the ceiling found, and what fix:workflow-shell may change."""

    findings: list[str]  # red
    lowered: dict[int, int]  # debt line number -> the block's new count
    stale: set[int]  # debt line numbers naming no block over the ceiling
    refused: list[str]  # red: a file not read, so nothing in it was judged


def measure(files: list[str]) -> tuple[list[tuple[str, Run, int]], dict[str, str]]:
    """Weigh every `run:` value in files, whatever its style (#1846).

    An alias is not weighed again: its text is its anchor's, held to
    the ceiling where the anchor is. A file yq cannot parse stops only
    its own weighing (#2500).

    Returns:
        (file, value, weight) for every value, in file order, and the
        refusal of each file that could not be read, by file.

    """
    weighed: list[tuple[str, Run, int]] = []
    refused: dict[str, str] = {}
    for f in files:
        try:
            weighed += [
                (f, run, weight(run.source)) for run in runs(Path(f)) if not run.alias
            ]
        except ValueError as err:
            refused[f] = str(err)
    return weighed, refused


def over_block(
    block: tuple[str, Run, int],
    named: Mapping[tuple[str, str], list[int]],
    listed: Mapping[tuple[str, str], Entry],
    debt: Path,
) -> str | None:
    """Judge one block over the ceiling against its debt entry.

    `named` holds the weight of every named block, by file and step
    name, and `listed` the debt's entries by the same key.

    Returns:
        The finding, or None when the entry covers the block.

    """
    f, run, n = block
    at = f"{f}:{place(run, 0)}"
    over = f"a run: block of {n} lines, over the {CEILING}-line ceiling"
    keyed = "— the debt file keys on the step name"
    if run.name is None:
        return f"{at}: {over}, in a step with no name {keyed}"
    key = (f, run.name)
    step = f"{at}: step '{run.name}'"
    sharing = len(named[key])
    if sharing > 1:
        return (
            f"{step} holds {over}, and {sharing} run: blocks here share that name "
            f"{keyed}"
        )
    entry = listed.get(key)
    if entry is None:
        return (
            f"{step} holds {over}, and {debt} does not list it "
            "— move the logic out (CONTRIBUTING.md)"
        )
    if n > entry.lines:
        return (
            f"{step} holds {n} lines, more than its debt entry's {entry.lines} "
            f"({debt}:{entry.lineno}) — the debt only shrinks"
        )
    return None


def judge(files: list[str], debt: Path) -> Verdict:
    """Hold every `run:` block in files to the ceiling, net of the debt.

    A file that cannot be read is a finding by name; its blocks are
    unknown, so its debt entries are not judged.

    Returns:
        The findings, plus the entries that shrank or went stale.

    """
    entries, red = read_debt(debt)
    listed = {(e.file, e.step): e for e in entries}
    weighed, refused = measure(files)
    named: dict[tuple[str, str], list[int]] = {}
    for f, run, n in weighed:
        if run.name is not None:
            named.setdefault((f, run.name), []).append(n)
    for block in weighed:
        if block[2] <= CEILING:
            continue
        finding = over_block(block, named, listed, debt)
        if finding:
            red.append(finding)
    lowered: dict[int, int] = {}
    stale: set[int] = set()
    for e in (x for x in entries if x.file not in refused):
        at = f"{debt}:{e.lineno}: step '{e.step}' in {e.file}"
        if (e.file, e.step) not in named:
            stale.add(e.lineno)
            red.append(f"{at} names no run: block — remove the entry ({SETTLE})")
            continue
        top = max(named[e.file, e.step])
        if top > CEILING:
            if top < e.lines:
                lowered[e.lineno] = top
            continue
        stale.add(e.lineno)
        red.append(
            f"{at} now fits the ceiling ({top} lines) — remove the entry ({SETTLE})"
        )
    return Verdict(red, lowered, stale, list(refused.values()))


def settled(text: str, verdict: Verdict) -> str:
    """Lower shrunk entries and drop stale ones. Never adds an entry.

    Returns:
        The debt file's new text.

    """
    out: list[str] = []
    for n, raw in enumerate(text.splitlines(), 1):
        if n in verdict.stale:
            continue
        fields = raw.split("\t")
        if n in verdict.lowered:
            fields[2] = str(verdict.lowered[n])
        out.append("\t".join(fields))
    return "\n".join(out) + "\n"


def settle(debt: Path, verdict: Verdict) -> None:
    """Write the debt file settled, when the verdict changes it."""
    if verdict.lowered or verdict.stale:
        text = decoded.load_text(debt.read_bytes())
        debt.write_text(settled(text, verdict))


def ceiling(files: list[str], debt: Path, *, write: bool) -> int:
    """Run the ceiling in lint or fix mode.

    Returns:
        The process exit status.

    """
    verdict = judge(files, debt)
    if write:
        if verdict.refused:
            # Settling without a file's blocks would drop its entries.
            for line in verdict.refused:
                findings.finding("", line)
            return 1
        settle(debt, verdict)
        print(
            f"fix:workflow-shell: {len(verdict.lowered)} entry(ies) lowered, "
            f"{len(verdict.stale)} removed; it never adds one",
        )
        return 0
    for n, count in sorted(verdict.lowered.items()):
        print(
            f"{debt}:{n}: the block now holds {count} lines — {SETTLE} lowers the entry"
        )
    found = [*verdict.refused, *verdict.findings]
    for line in found:
        findings.finding("", line)
    if found:
        findings.finding(
            "",
            f"{len(found)} finding(s) — a run: block holds "
            f"at most {CEILING} lines, and the debt file only shrinks",
        )
        return 1
    print(f"workflow-shell: every run: block fits {CEILING} lines or its debt entry")
    return 0


# The same ceiling on the second place shell lives (#1544): a mise
# task's shell. One number for shell, wherever it lives, counted by the
# same `weight`. The debt file keys on the config that declares the task
# and the task's name, which TOML makes unique within a config, so no
# body is ever unkeyed; a task file no config declares is keyed by its
# own path.
#
# Task shell lives in files (#2189): a stanza names its body with
# `file =`, and a file in one of mise's own task directories is a task
# by its path. A `run` holds no shell: it is absent, or a list whose
# every entry is a task reference (`{ task = "name" }`), the sequence
# mise runs in one process (coverage:adopt).
TASKS = Kind("task", "body", re.compile(r"(?<!\d)#1544(?!\d)"), "#1544")
TASK_SETTLE = "mise run fix:task-shell"
TASK_HEADER = """\
# Task shell debt (#1544): every mise task file over the 15-line
# ceiling that lint:task-shell holds, as the tree had it when the ceiling
# landed. The list only shrinks. lint:task-shell is red on a body over
# the ceiling that is not listed, on a listed body that grew past its
# number, and on an entry whose body is gone or now fits;
# fix:task-shell lowers a number that shrank and removes a stale entry.
# It writes entries only when this file does not exist: new logic goes
# to a helper (CONTRIBUTING.md, "Workflow shell").
#
# One entry per line, four tab-separated fields: the config file that
# declares the task (or the task file, for one no config declares), the
# task's name, the file's non-blank non-comment lines after its leading
# `set -euo pipefail`, and a `#` note naming the issue that removes it.
# The issue that extracts a body deletes its entry in the same pull
# request. A body no issue names yet carries `#1544 unassigned`.
#
# Generated from the tree by the lint's own counter
# (belt/embedded_shell.py), never typed.
"""
# The strict-mode line every task file opens with (#2189). It replaced
# the `[task_config] shell` pin's flags, which the ceiling never
# counted, so a leading one is not counted either; anywhere else it is
# a line like any other.
STRICT = "set -euo pipefail"
# mise's own task directories, beside a config's root: a file in one is
# a task named by its path, `:` for `/`, and `<group>/_default` names the
# group itself.
TASK_DIRS = (
    "mise-tasks",
    ".mise-tasks",
    "mise/tasks",
    ".mise/tasks",
    ".config/mise/tasks",
)
DEFAULT = "_default"
# The one template a stanza's `file` carries: `{{ env.NAME }}`, the
# belt's `{{ env.ORG_BELT_DIR }}`. Any other is not resolved here.
ENV_RE = re.compile(r"\{\{\s*env\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
# Where a config sits under its root: `mise/config.toml` and
# `.config/mise/conf.d/x.toml` both belong to the directory above.
CONFIG_DIRS = frozenset({"mise", ".mise", ".config", "conf.d"})

# `mise run` as a command, and what may legally stand between it and the
# start of a command. The operators are what ends one command and begins
# the next — `$(` reaches command position through its `(` — and the
# words are the ones a command may follow while still being the command:
# an assignment prefix, and the shell keywords.
MISE_RUN_RE = re.compile(r"\bmise\s+run\b")
COMMAND_BREAK_RE = re.compile(r"[;&|(){}`\n]")
ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
COMMAND_PREFIXES = frozenset(
    {
        "!",
        "if",
        "elif",
        "then",
        "else",
        "do",
        "while",
        "until",
        "exec",
        "command",
        "env",
        "time",
        "nohup",
    },
)
# The marker that answers for an invocation, `capability-boundary:`-shaped:
# absolute by default, and every exception a named, lintable reason. An
# empty marker is not a marker — the reason is the whole point.
NESTED_MARKER_RE = re.compile(r"#.*\bnested-mise:\s*\S")
# What may precede a `#` for it to open a comment: nothing, whitespace, or
# an operator. Inside a word (`${x#y}`, `url#frag`) it does not.
COMMENT_OPENERS = frozenset(" \t\n;&|(")


class TaskFile(NamedTuple):
    """One task's file: its key in the debt file, and the file it is."""

    config: str  # the declaring config, or the task file for an undeclared one
    name: str
    file: Path


class TaskBody(NamedTuple):
    """One task's shell: its key in the debt file, and the file it is."""

    config: str  # the declaring config, or the task file for an undeclared one
    name: str
    file: Path
    source: str


def task_body(task: TaskFile) -> TaskBody:
    """Read one task's shell from its file.

    Returns:
        The body, keyed by its config and task name.

    """
    source = decoded.load_text(task.file.read_bytes())
    return TaskBody(task.config, task.name, task.file, source)


def task_weight(source: str) -> int:
    """Count a task file's lines that are neither blank nor a comment.

    The leading `set -euo pipefail` is not counted: it is the pin's
    flags, moved into the file (#2189).

    Returns:
        The number the ceiling is held against.

    """
    lines = [x for x in source.splitlines() if counted(x)]
    if lines and lines[0].strip() == STRICT:
        lines = lines[1:]
    return len(lines)


def config_root(path: Path) -> Path:
    """Return the directory a mise config resolves its task paths against.

    Returns:
        The config's directory, above any `mise/`, `.config/` or
        `conf.d/` it sits in.

    """
    return next(d for d in path.parents if d.name not in CONFIG_DIRS)


def task_name(path: str) -> str | None:
    """Name the task a file in one of mise's task directories is.

    The path is read as components: a task directory is the first run of
    whole components equal to its own, and one that only ends in its
    name is passed over (#2465).

    Returns:
        The task's name, or None for a file in no task directory.

    """
    parts = path.split("/")
    for d in TASK_DIRS:
        own = d.split("/")
        at = next(
            (i for i in range(len(parts)) if parts[i : i + len(own)] == own), None
        )
        rest = "" if at is None else "/".join(parts[at + len(own) :])
        if rest:
            name = rest.replace("/", ":")
            return name.removesuffix(f":{DEFAULT}") if name != DEFAULT else None
    return None


def shell_in_run(run: object) -> bool:
    """Say whether a task's `run` holds shell.

    Returns:
        True for a string, or a list holding anything but a task
        reference.

    """
    if run is None:
        return False
    if not decoded.is_array(run):
        return True
    return not all(
        decoded.is_object(step) and isinstance(step.get("task"), str) for step in run
    )


def resolved(
    raw: str, path: Path, given: Mapping[str, str] | None = None
) -> Path | str:
    """Resolve a stanza's `file` as mise does: its env, then its root.

    `given` names variables ahead of the environment: a caller that
    knows the belt's directory states it (belt/gate_shard.py).

    Returns:
        The task file's path, or what stops it resolving.

    """
    known = {**os.environ, **(given or {})}

    def env(match: re.Match[str]) -> str:
        return known[required(match, 1)]

    try:
        text = ENV_RE.sub(env, raw)
    except KeyError:
        return f'`file = "{raw}"` names a variable this environment does not set'
    if "{{" in text or "{%" in text:
        return f'`file = "{raw}"` carries a template this lint cannot resolve'
    # An absolute path joins as itself.
    return config_root(path) / text


def own_belt(data: dict[str, object], path: Path) -> dict[str, str]:
    """Name the belt a config is, where its own `[env]` says it is one.

    ORG_BELT_DIR is the directory of the belt config that defines it, so
    a tracked config defining it resolves `{{ env.ORG_BELT_DIR }}` to
    its own directory: the tree under review, never the belt the
    environment carries (in CI the delivered `.org-canon`, locally the
    pin's cache tree), whose files are another commit's.

    Returns:
        ORG_BELT_DIR as this config's own directory, or nothing.

    """
    env = data.get("env")
    tables = env if decoded.is_array(env) else [env]
    if any(decoded.is_object(t) and "ORG_BELT_DIR" in t for t in tables):
        return {"ORG_BELT_DIR": str(path.parent)}
    return {}


def config_tasks(f: str) -> tuple[list[TaskFile], list[str]]:
    """Read the task files one mise config declares.

    Returns:
        Each file its stanzas name with `file`, and one finding per
        `run` that holds shell and per `file` that names nothing.

    Raises:
        UndecodableError: the file is not TOML, or its `tasks` is not a
            table; the text names the file.

    """
    path = Path(f)
    try:
        data = decoded.load_toml(path.read_bytes())
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(f"{path}: not TOML: {err}") from None
    tasks = data.get("tasks") or {}
    if not decoded.is_object(tasks):
        raise decoded.UndecodableError(f"{path}: tasks is not a table")
    declared: list[TaskFile] = []
    red: list[str] = []
    given = own_belt(data, path)
    for name, task in tasks.items():
        if not decoded.is_object(task):
            continue
        if shell_in_run(task.get("run")):
            red.append(
                f"{path}: task '{name}' carries shell in `run` — move it to an "
                "executable file and name it with `file =` (a `run` may only "
                "list task references, #2189)"
            )
        raw = task.get("file")
        if not isinstance(raw, str):
            continue
        target = resolved(raw, path, given)
        if isinstance(target, str) or not target.is_file():
            why = target if isinstance(target, str) else f"{target} is not a file"
            red.append(f"{path}: task '{name}': {why}")
            continue
        declared.append(TaskFile(f, name, target))
    return declared, red


def task_files(
    files: list[str],
) -> tuple[list[TaskBody], list[str], dict[str, str]]:
    """Read every task's shell from the configs and task files named.

    A task file a config's stanza names is that stanza's body; one no
    stanza names is a task of its own, by its path in mise's task
    directory. A config that cannot be decoded stops only its own
    reading (#2500); with one unread, no task file is known to be
    undeclared, so none is read as a task of its own. A body that does
    not read is not a config's refusal: it ends the command.

    Returns:
        Each body with its key, the configs' findings, and the refusal
        of each config that could not be decoded, by config.

    """
    tasks: list[TaskFile] = []
    red: list[str] = []
    refused: dict[str, str] = {}
    for f in (x for x in files if x.endswith(".toml")):
        try:
            declared, found = config_tasks(f)
        except decoded.UndecodableError as err:
            refused[f] = str(err)
            continue
        tasks += declared
        red += found
    if not refused:
        claimed = {t.file.resolve() for t in tasks}
        for f in (x for x in files if not x.endswith(".toml")):
            name = task_name(f)
            target = Path(f)
            if name is None or target.resolve() in claimed or not target.is_file():
                continue
            tasks.append(TaskFile(f, name, target))
    # The bodies are read after the configs, out of the handler's reach:
    # a task file that does not read is no refusal of its config's.
    return [task_body(t) for t in tasks], red, refused


class Scanned(NamedTuple):
    """A body as bash reads it: what is code, and where its comments are."""

    text: str  # the source, quoted and commented characters blanked
    comments: list[int]  # the offset of each comment's `#`; it ends its line


def scan(source: str) -> Scanned:
    """Read a body as bash does: its quoted spans, escapes and comments.

    Quote state is carried ACROSS lines, because a body's quoted spans
    routinely are: the awk programs in this belt run to fifty lines
    inside one `'…'`. Reading line by line would end each span at the
    newline and read the program text as shell.

    The text is the same length as `source`, so an offset into it is
    an offset into the original. Its newlines are in place except an
    escaped one: a line continuation is blanked, because the two lines
    it joins are one command. So a LINE number is counted in the
    source, never here (#1332).

    Returns:
        The source with quoted and commented characters replaced by
        spaces, and where each comment's `#` is.

    """
    out: list[str] = []
    comments: list[int] = []
    quote: str | None = None
    comment = False  # pragma: no mutate -- None is falsy as False is; every read is a truth test
    chars = enumerate(source)
    for index, char in chars:
        if char == "\n":
            comment = False  # pragma: no mutate -- None is falsy as False is; every read is a truth test
            out.append(char)
        elif comment:
            out.append(" ")
        elif quote is not None:
            # A backslash escapes inside "…" and is literal inside '…'.
            if quote == '"' and char == "\\" and index + 1 < len(source):
                out.append(" ")
                next(chars)
            elif char == quote:
                quote = None
            out.append(" ")
        elif char in {"'", '"'}:
            quote = char
            out.append(" ")
        elif char == "\\" and index + 1 < len(source):
            out.append("  ")
            next(chars)
        elif char == "#" and (index == 0 or source[index - 1] in COMMENT_OPENERS):
            comment = True
            comments.append(index)
            out.append(" ")
        else:
            out.append(char)
    return Scanned("".join(out), comments)


def scrub(source: str) -> str:
    """Blank every quoted span and comment tail, preserving offsets.

    Returns:
        `scan`'s text: the source with quoted and commented characters
        replaced by spaces.

    """
    return scan(source).text


def nested_runs(source: str) -> Iterator[int]:
    """Find every `mise run` one body EXECUTES, as a 0-based line index.

    Executed, not merely written: a remedy a task echoes to a human MAY
    say "run mise run fix:x", and lint:audit-scheduled greps the workflows
    for that very string. Both are quoted, so `scrub` has already removed
    them; what is left is judged by position, so `echo mise run fix:x`
    is text too and only a command is a command.

    Yields:
        The line index, within `source`, of each executed invocation.

    """
    scrubbed = scrub(source)
    for match in MISE_RUN_RE.finditer(scrubbed):
        before = scrubbed[: match.start()]
        cut = max(
            (b.end() for b in COMMAND_BREAK_RE.finditer(before)),
            default=0,  # pragma: no mutate -- a None start slices from 0 too
        )
        head = before[cut:]
        if all(
            word in COMMAND_PREFIXES or ASSIGNMENT_RE.match(word)
            for word in head.split()
        ):
            # Counted in the source: scrub blanks a continued newline, so
            # counting here put every run after one on the line above.
            yield source[: match.start()].count("\n")


def excused(source: str, index: int) -> bool:
    """Say whether a marker answers for the invocation on line `index`.

    On the line itself, or anywhere in the run of comment lines directly
    above it — which is where a reason long enough to BE a reason fits.
    A blank line or any code between the two ends the block: a marker
    must sit against the thing it excuses, or it becomes a comment about
    something else.

    A run on a continued line is answered for at the line its command
    starts on: the marker sits above the command, not inside it.

    The body is read as `scan` reads it, the one reader of what bash
    continues and what it comments (#1872): a line continues only where
    its newline is escaped, so a line ending in an escaped space or an
    escaped backslash ends its command; and a marker is a comment, never
    text in quotes.

    Returns:
        True when a `# nested-mise: <reason>` marker covers the line.

    """
    scanned = scan(source)
    breaks = [at for at, char in enumerate(source) if char == "\n"]
    # Where each line starts: the text's start, and one past each break.
    starts = [0, *(at + 1 for at in breaks)]
    # Each comment by the line it is on: the breaks before its `#`.
    notes = {bisect.bisect_left(breaks, at): at for at in scanned.comments}

    def marked(line: int) -> bool:
        end = breaks[line] if line < len(breaks) else len(source)
        return line in notes and bool(NESTED_MARKER_RE.match(source, notes[line], end))

    def alone(line: int) -> bool:
        return line in notes and not source[starts[line] : notes[line]].strip()

    if marked(index):
        return True
    # A continued command starts on the line after the last newline bash
    # does not continue (`scan` blanks a continued one), and that is the
    # line a marker sits against (#1332).
    index = bisect.bisect_right(breaks, scanned.text[: starts[index]].rfind("\n"))
    for above in range(index - 1, -1, -1):
        if not alone(above):
            return False
        if marked(above):
            return True
    return False


def nested(bodies: list[TaskBody]) -> list[str]:
    """Name every task file that executes `mise run` without a marker.

    The structural form of #82's lesson, which the belt had been carrying
    as a comment while three of its own tasks broke it (#764). A nested
    mise races the parallel `lint:*` fan-out `ci` runs and fails to
    resolve its own lockfile; the task that does it is usually a lint
    reaching for its own `fix:` half, and the red it produces names no
    finding, which is the least debuggable failure a gate can produce.

    The remedy is a derivation both halves invoke — the `belt badges`
    pattern — or mise's own `depends`, which composes tasks without a
    second mise. Where invoking a task BY NAME is genuinely the job, the
    marker says so and stays lintable.

    Returns:
        One finding per unexcused invocation, each carrying the remedy.

    """
    found: list[str] = []
    for body in bodies:
        for index in nested_runs(body.source):
            if excused(body.source, index):
                continue
            found.append(
                f"{body.file}:{index + 1}: {body.name}: the task executes `mise run` "
                "— a nested mise races the parallel lint fan-out and cannot "
                "resolve its own lockfile, which made `mise run ci` unrunnable "
                "locally (#82). Share the step as a script both tasks invoke, "
                "or compose with `depends = [...]`; if dispatching by name is "
                "the job, answer for it with a `# nested-mise: <why>` comment "
                "on or above the line.",
            )
    return found


def judge_tasks(
    bodies: list[TaskBody], debt: Path, refused: Mapping[str, str]
) -> tuple[Verdict, dict[tuple[str, str], int]]:
    """Hold every task body to the ceiling, net of the debt.

    `refused` holds each config that could not be decoded. Its bodies
    are unknown, and so, with one unread, are the task files no config
    declares: an entry keyed by either is not judged.

    Returns:
        The verdict, and the weight of each body over the ceiling, by
        its config and task name.

    """
    entries, red = read_debt(debt, TASKS)
    listed = {(e.file, e.step): e for e in entries}
    weighed = {(b.config, b.name): task_weight(b.source) for b in bodies}
    over = {key: n for key, n in weighed.items() if n > CEILING}
    for (file, name), weight in over.items():
        at = f"{file}: task '{name}'"
        e = listed.get((file, name))
        if e is None:
            red.append(
                f"{at} holds a body of {weight} lines, over the {CEILING}-line "
                f"ceiling, and {debt} does not list it — move the logic out "
                "(CONTRIBUTING.md)"
            )
        elif weight > e.lines:
            red.append(
                f"{at} holds {weight} lines, more than its debt entry's "
                f"{e.lines} ({debt}:{e.lineno}) — the debt only shrinks"
            )
    lowered: dict[int, int] = {}
    stale: set[int] = set()
    judged = (
        e
        for e in entries
        if e.file not in refused and (not refused or e.file.endswith(".toml"))
    )
    for e in judged:
        at = f"{debt}:{e.lineno}: task '{e.step}' in {e.file}"
        n = weighed.get((e.file, e.step))
        if n is not None and n > CEILING:
            if n < e.lines:
                lowered[e.lineno] = n
            continue
        stale.add(e.lineno)
        if n is None:
            red.append(f"{at} names no task body — remove the entry ({TASK_SETTLE})")
        else:
            red.append(
                f"{at} now fits the ceiling ({n} lines) — remove the entry "
                f"({TASK_SETTLE})"
            )
    return Verdict(red, lowered, stale, list(refused.values())), over


def generated(over: Mapping[tuple[str, str], int]) -> str:
    """Write a new debt file listing every body over the ceiling.

    Returns:
        The file's text: the header, then one entry per body.

    """
    rows = "".join(
        f"{file}\t{name}\t{n}\t# #1544 unassigned\n" for (file, name), n in over.items()
    )
    return TASK_HEADER + rows


def task_ceiling(files: list[str], debt: Path, *, write: bool) -> int:
    """Run the task-shell lint, or settle its debt file.

    Lint mode reds shell in a `run`, a `file` that names nothing, a task
    that executes `mise run` unanswered (#764), and a body over the
    ceiling net of the debt. Fix mode settles an existing debt file
    down and never adds to it. A repository with no debt file gets one
    generated, listing every body over the ceiling: that is how the
    file is first written (the canon's when the ceiling landed, a
    consumer's in the pull request that takes the pin), and the lint
    holds it from then on.

    Returns:
        The process exit status.

    """
    bodies, shaped, refused = task_files(files)
    verdict, over = judge_tasks(bodies, debt, refused)
    if write:
        if verdict.refused:
            # Writing without a config's bodies would drop its entries.
            for line in verdict.refused:
                findings.finding("", line)
            return 1
        if not debt.is_file():
            if over:
                debt.parent.mkdir(parents=True, exist_ok=True)
                debt.write_text(generated(over))
            print(
                f"fix:task-shell: no debt file; generated {debt} with "
                f"{len(over)} entry(ies)"
                if over
                else "fix:task-shell: every task body fits; no debt file needed"
            )
            return 0
        settle(debt, verdict)
        print(
            f"fix:task-shell: {len(verdict.lowered)} entry(ies) lowered, "
            f"{len(verdict.stale)} removed; it never adds one to an existing file",
        )
        return 0
    for n, count in sorted(verdict.lowered.items()):
        print(
            f"{debt}:{n}: the body now holds {count} lines — {TASK_SETTLE} "
            "lowers the entry"
        )
    found = [*verdict.refused, *shaped, *nested(bodies), *verdict.findings]
    for line in found:
        findings.finding("", line)
    if found:
        findings.finding(
            "",
            f"{len(found)} finding(s) — task shell lives in a file of at most "
            f"{CEILING} lines, the debt file only shrinks, and no task runs "
            "`mise run` unanswered",
        )
        return 1
    print(
        f"task-shell: every task body fits {CEILING} lines or its debt entry "
        f"({len(over)} over the ceiling, all listed)"
    )
    return 0


# The task-shell selection: every mise config by name, and every file in
# a task directory, none under vendor/.
TASK_SHELL = (
    ":!vendor/**",
    "*mise.toml",
    "*mise.*.toml",
    "*mise/config.toml",
    "*mise/config.*.toml",
    "*mise-tasks/*",
    "*mise/tasks/*",
)


class Args(argparse.Namespace):
    """The arguments, typed as the parser declares them."""

    no_format: bool
    no_lint: bool
    write: bool
    ceiling: str | None
    task_ceiling: str | None


def selected(args: Args) -> tuple[list[str], str]:
    """Read the files a mode holds, tracked only.

    Returns:
        The files, and what the task says when there are none.

    """
    if args.task_ceiling:
        return tracked(*TASK_SHELL), "no mise config or task file tracked"
    if args.ceiling:
        held = [*selections.selected("actions"), *selections.selected("templates")]
        return held, "no workflows, actions or templates"
    return selections.selected("actions"), "no workflows or actions"


def main(argv: list[str]) -> int:
    """Entry point: check the files the mode holds.

    Returns:
        The process exit status.

    """
    ap = argparse.ArgumentParser(prog="belt embedded-shell", description=__doc__)
    ap.add_argument("--no-format", action="store_true")
    ap.add_argument("--no-lint", action="store_true")
    ap.add_argument("--write", action="store_true", help="format blocks in place")
    ap.add_argument(
        "--ceiling",
        metavar="DEBT",
        help="hold blocks to the line ceiling, net of this debt file (#1352)",
    )
    ap.add_argument(
        "--task-ceiling",
        metavar="DEBT",
        help="hold mise task shell to its rules and the ceiling, net of this debt",
    )
    args = ap.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )

    files, none = selected(args)
    if not files:
        if args.write and (args.ceiling or args.task_ceiling):
            # A fixer of a debt file says it has nothing to fix.
            print(f"{findings.task_name()}: {none}, nothing to fix")
            return 0
        return skipped(none)
    if args.ceiling:
        return ceiling(files, Path(args.ceiling), write=args.write)
    if args.task_ceiling:
        return task_ceiling(files, Path(args.task_ceiling), write=args.write)

    if not args.write:
        return lint_all(files, fmt=not args.no_format, lint=not args.no_lint)
    return rewrite_all(files)


def rewrite_all(files: list[str]) -> int:
    """Format every literal `run:` block in files, in place.

    Returns:
        The process exit status: 1 after a file yq cannot parse is
        refused by name, never read as empty.

    """
    try:
        total = sum(rewrite(Path(f)) for f in files)
    except ValueError as err:
        findings.finding("", str(err))
        return 1
    print(f"embedded-shell: reformatted {total} run: block(s)")
    return 0


def lint_all(files: list[str], *, fmt: bool, lint: bool) -> int:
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
                red += check(Path(f), fmt=fmt, lint=lint, source_path=source_path)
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
