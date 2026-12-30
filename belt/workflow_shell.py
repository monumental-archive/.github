"""lint:workflow-shell: a `run:` block holds at most 15 lines (#1352).

The action files and the workflow templates (belt/selections.py),
tracked only: every `run:` value belt/run_values.py reads is weighed,
whatever its interpreter and style. A block over the ceiling is listed
in DEBT by file and step name at its exact line count, or it is red;
so is an entry that no longer says what the tree holds. No workflow,
action or template tracked is a clean skip.
"""

import argparse
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, findings, run_values, selections, workflow_command
from belt.shell_ceiling import CEILING, weight
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Mapping

    from belt.run_values import Run

# The blocks a repository keeps over the ceiling; no file is no debt.
DEBT = Path("security/workflow-shell-debt.txt")
# One entry per block allowed over the ceiling: file, step name, lines,
# and a `#` note naming an issue — tab-separated, read with str.split so
# an empty field is an error rather than a shift. The number is exact
# (#3097): a block that moved either way is red until a reviewed line
# says so.
DEBT_FIELDS = 4
ISSUE_RE = re.compile(r"#\d+")
# A line count as an entry spells it: ASCII digits, since int() takes `٣` and
# every script's others (#1555 was `²`), and no more of them than a file has
# lines, since int() refuses a number thousands of digits long.
COUNT_RE = re.compile(r"[0-9]{1,9}")


class Entry(NamedTuple):
    """One debt-file line naming a block allowed over the ceiling."""

    file: str
    step: str
    lines: int
    lineno: int


def parse_entry(raw: str, lineno: int) -> Entry | str:
    """Read one debt line, the file's line `lineno`.

    Returns:
        The entry, or what is wrong.

    """
    fields = raw.split("\t")
    if len(fields) != DEBT_FIELDS or not all(fields):
        return (
            "an entry is <file>, <step name>, <lines>, `# <issue>`, "
            f"tab-separated — this line has {len(fields)} field(s)"
        )
    file, step, count, note = fields
    if not COUNT_RE.fullmatch(count) or int(count) <= CEILING:
        return f"'{count}' is not a line count over the {CEILING}-line ceiling"
    if not note.startswith("#") or not ISSUE_RE.search(note):
        return "the note is a `#` comment naming an issue"
    return Entry(file, step, int(count), lineno)


def read_debt(path: Path) -> tuple[list[Entry], list[str]]:
    """Parse the debt file; a missing file is an empty debt.

    Returns:
        The entries, and one finding per line that is not a valid entry.

    """
    if not path.is_file():
        return [], []
    entries: list[Entry] = []
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    text = decoded.text_file(path)
    for n, raw in enumerate(decoded.lines(text), 1):
        if not raw.strip() or raw.startswith("#"):
            continue
        entry = parse_entry(raw, n)
        if isinstance(entry, str):
            errors.append(f"{path}:{n}: {entry}")
        elif (entry.file, entry.step) in seen:
            errors.append(
                f"{path}:{n}: step '{entry.step}' in {entry.file} is listed twice"
            )
        else:
            seen.add((entry.file, entry.step))
            entries.append(entry)
    return entries, errors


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
                (f, run, weight(run.source))
                for run in run_values.runs(Path(f))
                if not run.alias
            ]
        except decoded.UndecodableError as err:
            refused[f] = f"{f}: {err}"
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
        The finding, or None when the entry holds the block's number.

    """
    f, run, n = block
    at = f"{f}:{run_values.place(run, 0)}"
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
    if n != entry.lines:
        return (
            f"{step} holds {n} lines, and its entry ({debt}:{entry.lineno}) says "
            f"{entry.lines}: an entry's number is exact, so write {n} there by hand"
        )
    return None


def judge(files: list[str], debt: Path) -> list[str]:
    """Hold every `run:` block in files to the ceiling or its exact entry.

    A file that cannot be read is a finding by name; its blocks are
    unknown, so its debt entries are not judged.

    Returns:
        The findings, each unread file's first.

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
    for e in (x for x in entries if x.file not in refused):
        at = f"{debt}:{e.lineno}: step '{e.step}' in {e.file}"
        weights = named.get((e.file, e.step))
        if weights is None:
            red.append(f"{at} names no run: block — remove the entry")
        elif max(weights) <= CEILING:
            red.append(
                f"{at} now fits the ceiling ({max(weights)} lines) — remove the entry"
            )
    return [*refused.values(), *red]


def ceiling(files: list[str], debt: Path) -> int:
    """Run the workflow-shell lint.

    Returns:
        The process exit status.

    """
    found = judge(files, debt)
    for line in found:
        findings.finding("", line)
    if found:
        findings.finding(
            "",
            f"{len(found)} finding(s) — a run: block holds at most {CEILING} lines, "
            "or exactly the number its debt entry says",
        )
        return 1
    workflow_command.say(
        f"workflow-shell: every run: block holds at most {CEILING} lines, "
        "or exactly the number its debt entry says"
    )
    return 0


def main(argv: list[str]) -> int:
    """Hold every tracked `run:` block to the ceiling, or to its entry.

    Returns:
        The process exit status.

    """
    argparse.ArgumentParser(
        prog="belt workflow-shell", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = [*selections.selected("actions"), *selections.selected("templates")]
    if not files:
        return skipped("no workflows, actions or templates")
    return ceiling(files, DEBT)
