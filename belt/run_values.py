"""The one reader of `run:` values (#1846, #3098).

A `run:` value is read by the parser, `workflow_yaml.runs()` on the
belt's pinned yq, so every one is read however the YAML spells it, and
no command holds a YAML grammar. Two commands read them here:
`belt embedded-shell` hands each to shfmt and shellcheck, and
`belt workflow-shell` holds each to the line ceiling, so the two see
the same values and no others.
"""

from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, workflow_yaml

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

# The styles yq reports whose lines are not one single line (#1396,
# #1846). A literal block (`|`, any chomping or indentation indicator,
# any header comment) is the script bash runs, line for line; a folded
# one (`>`) has its lines joined before bash sees it. Every other style
# is a value on one line: plain, single- or double-quoted.
LITERAL = "literal"
FOLDED = "folded"


class Run(NamedTuple):
    """One `run:` value, as the parser reads it (#1846)."""

    line: int  # 1-based line of the value: a block's header, or the value
    style: str  # yq's: literal, folded, single, double, or '' for plain
    text: str  # what bash receives, folded and chomped
    source: str  # the lines the ceiling counts: the file's, for a folded block
    shell: str  # the step's `shell:`, lowercased, or 'bash'
    name: str | None  # the step's `name:`, or None when it has none
    alias: bool  # the value is `*name`: its anchor's, read there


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
