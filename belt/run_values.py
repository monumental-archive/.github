"""The one reader of `run:` values (#1846, #3098).

A `run:` value is read by the parser, `workflow_yaml.runs()` on the
belt's pinned yq, so every one is read however the YAML spells it, and
no command holds a YAML grammar. Three commands read them here.
`belt workflow-shell` holds each to the line ceiling. `belt
embedded-shell` hands those that are shell (`linted`) to shfmt, and
`belt bash-portability` holds the same ones to bash
3.2, so the two see the same values and no others.
"""

from typing import TYPE_CHECKING, NamedTuple, Protocol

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
    alias: bool  # a `*name` whose script another Run gives, where it is written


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
    cannot parse, is an UndecodableError on that file.

    Yields:
        One Run per non-empty value, whatever its interpreter.

    """
    lines = decoded.text_file(path).split("\n")
    yield from runs_from(lines, workflow_yaml.runs(path))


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
    """Say whether a value runs under bash or sh, as arbitre reads it.

    arbitre hands shellcheck a value whose
    shell is `bash` or `sh`, or a command line starting with either, and
    skips every other: `pwsh`, `zsh` and `dash` are not bash (#2465).

    Returns:
        True for the values the shell laws judge.

    """
    return run.shell in {"bash", "sh"} or run.shell.startswith(("bash ", "sh "))


def linted(path: Path) -> Iterator[Run]:
    """Yield every value that is shell to judge: bash or sh, each script once.

    An alias adds no second finding to a script judged already. That is one
    given above it under the same shell: where only another shell runs it
    there, Python say, it is judged at the alias (#3654). A file that does
    not read is `runs`'s refusal.

    Yields:
        One Run per value to judge.

    """
    judged: set[tuple[str, str]] = set()
    for run in filter(shell_family, runs(path)):
        script_and_shell = run.text, run.shell
        if not run.alias or script_and_shell not in judged:
            judged.add(script_and_shell)
            yield run


class Written(Protocol):
    """A value's line and style, as the parser reads them (#3454)."""

    @property
    def line(self) -> int:
        """The 1-based line of the value: a block's header, or the value."""
        ...

    @property
    def style(self) -> str:
        """yq's: literal, folded, single, double, or '' for plain."""
        ...


def place(value: Written, offset: int) -> int:
    """Put a line of a value's text back on the file's line (#1846).

    A literal block's text line `offset` (0-based) is that many lines
    after its first body line; a folded block's lines are not the
    text's, so every line lands on its first body line; any other value
    is placed on its own line.

    Returns:
        The 1-based line in the file.

    """
    if value.style == LITERAL:
        return value.line + 1 + offset
    if value.style == FOLDED:
        return value.line + 1
    return value.line
