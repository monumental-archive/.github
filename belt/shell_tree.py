"""The one reader of what a shell script runs, from shfmt's parse (#3621).

`shfmt --to-json` prints a script's syntax tree, and `read` takes from it
what the belt asks of shell: the commands, the names `export` is given, and
the comments. shfmt decides what is a command and what is only text, so one
in a quoted `"$(…)"` or a here-document's `$(…)` is read, and one written in
a string, a here-document's text or a comment is not.
"""

import os
import subprocess
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, findings

if TYPE_CHECKING:
    from collections.abc import Iterator

# `-ln=auto` picks the dialect as shfmt does unasked, by the script's name and
# then its shebang. It is said because shfmt given a parser flag opens no
# .editorconfig, whose `shell_variant` would pick it instead.
SHFMT = ["shfmt", "-ln=auto", "--to-json"]
# What stands in a word for each expansion in it: `X${a}` reads as `X$`. No
# variable's name and no command's holds it.
EXPANSION = "$"
# The parts of a word that say their own text.
TEXT = frozenset({"Lit", "SglQuoted", "DblQuoted"})


class UnparsedError(findings.RefusedError):
    """A script shfmt cannot parse, in shfmt's words."""


class Word(NamedTuple):
    """One word of a command, its quotes taken off."""

    line: int
    text: str


class Command(NamedTuple):
    """One command, wherever in the script it stands."""

    line: int  # where it starts: its first assignment, or its first word
    assigned: list[str]  # the names assigned in front of it
    words: list[Word]  # none for an assignment that stands alone


class Comment(NamedTuple):
    """One comment."""

    text: str  # what follows its `#`
    alone: bool  # nothing stands in front of it on its line


class Script(NamedTuple):
    """What a script runs, exports and says. Every line is counted from 1."""

    commands: list[Command]
    exports: list[str]  # each word `export` is given, up to its `=`
    comments: dict[int, Comment]  # by line


def _nodes(tree: object) -> Iterator[dict[str, object]]:
    """Walk a syntax tree, a node before what it holds.

    Yields:
        Every object in it.

    """
    if decoded.is_object(tree):
        yield tree
        for value in tree.values():
            yield from _nodes(value)
    elif decoded.is_array(tree):
        for value in tree:
            yield from _nodes(value)


def _place(node: dict[str, object], key: str, what: str) -> tuple[int, int]:
    """Read the position a node keeps under a key.

    Its column is not read: shfmt counts one no further than 16383, and
    gives 0 past it. It counts lines to 262143, and gives 0 past them.

    Returns:
        Its line, from 1, and its offset in the script, in bytes from 0.

    Raises:
        UndecodableError: shfmt gives no line.

    """
    at = decoded.as_object(node.get(key), f"{what}'s {key}")
    line = decoded.as_int(at.get("Line"), f"{what}'s Line")
    if line < 1:
        raise decoded.UndecodableError(f"{what} is on no line shfmt counts")
    return line, decoded.as_int(at.get("Offset"), f"{what}'s Offset")


def _text(node: object) -> str:
    """Read what a word, or a part of one, says.

    shfmt leaves out what is empty: `''` has no `Value`, `""` no `Parts`.

    Returns:
        Its text without its quotes, EXPANSION for each expansion.

    """
    part = decoded.as_object(node, "a word")
    if "Parts" in part:
        return "".join(map(_text, decoded.as_array(part["Parts"], "a word's Parts")))
    if decoded.as_str(part.get("Type"), "a word's Type") in TEXT:
        return decoded.as_str(part.get("Value", ""), "a word's Value")
    return EXPANSION


def _word(node: object) -> Word:
    """Read one word of a command.

    Returns:
        The word.

    """
    line, _ = _place(decoded.as_object(node, "a word"), "Pos", "a word")
    return Word(line, _text(node))


def _name(assign: object) -> str:
    """Read the name an assignment, or a word of `export`'s, gives.

    shfmt names it, but for a word it cannot: one in quotes, an option, or a
    name built from an expansion.

    Returns:
        The name, or such a word up to its `=`.

    """
    node = decoded.as_object(assign, "an assignment")
    if "Name" in node:
        name = decoded.as_object(node["Name"], "an assignment's Name")
        return decoded.as_str(name.get("Value"), "a name's Value")
    return _text(node.get("Value")).partition("=")[0]


def _command(node: dict[str, object]) -> Command:
    """Read one `CallExpr`.

    Returns:
        The command.

    """
    assigns = decoded.as_array(node.get("Assigns", []), "a command's Assigns")
    args = decoded.as_array(node.get("Args", []), "a command's Args")
    line, _ = _place(node, "Pos", "a command")
    return Command(line, [*map(_name, assigns)], [*map(_word, args)])


def _exports(node: dict[str, object]) -> list[str]:
    """Read the names one `DeclClause` exports.

    Returns:
        Each; none for `local`, `declare` and the rest.

    """
    variant = decoded.as_object(node.get("Variant"), "a declaration's Variant")
    if variant.get("Value") != "export":
        return []
    args = decoded.as_array(node.get("Args", []), "a declaration's Args")
    return [_name(arg) for arg in args]


def _script(text: bytes, tree: object) -> Script:
    """Read a script from its syntax tree.

    A comment is a node with a `Hash`: shfmt gives an empty one no `Text`.

    Returns:
        What it runs, exports and says.

    """
    nodes = list(_nodes(tree))
    comments: dict[int, Comment] = {}
    for node in nodes:
        if "Hash" in node:
            line, offset = _place(node, "Hash", "a comment")
            said = decoded.as_str(node.get("Text", ""), "a comment's Text")
            before = text[text.rfind(b"\n", 0, offset) + 1 : offset]
            comments[line] = Comment(said, alone=not before.strip())
    return Script(
        [_command(node) for node in nodes if node.get("Type") == "CallExpr"],
        [
            exported
            for node in nodes
            if node.get("Type") == "DeclClause"
            for exported in _exports(node)
        ],
        comments,
    )


def read(text: bytes, name: str) -> Script:
    """Read one script.

    `name` picks the dialect, as shfmt picks it for a file.

    Returns:
        What it runs, exports and says.

    Raises:
        UndecodableError: what shfmt prints is no tree this reads; the
            subject is `name`.
        UnparsedError: shfmt cannot parse it, likewise.

    """
    parsed = subprocess.run(
        [*SHFMT, f"--filename={name}"], input=text, capture_output=True
    )
    if parsed.returncode != 0:
        words = parsed.stderr.removeprefix(os.fsencode(f"{name}:"))
        raise UnparsedError(
            words.decode(errors="backslashreplace").strip(), subject=name
        )
    try:
        return _script(text, decoded.load_json(parsed.stdout))
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=name) from err
