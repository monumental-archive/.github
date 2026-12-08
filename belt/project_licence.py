"""Read the project's licence expression, the one both derivations state.

`fix:badges` renders it on the licence shield and `fix:citation` writes
it into CITATION.cff. Both call `reuse` and `licence` here, in process,
so the two cannot disagree (#1589).

`REUSE.toml`'s annotations name every expression the tree's files are
under. Where they all name one, that is the project's licence. Where
they name several (the canon's own 0BSD beside edtf's MIT OR Apache-2.0
on the fixtures copied from it), nothing here can know which is the
project's, so the repository says so once in `.badge-states` as
`licence <SPDX expression>`, and that line must name an expression
`REUSE.toml` declares: a licence no file is under is not the project's.
`licence` returns "" when `REUSE.toml` names none, which each caller
reports in its own words.

A refusal the derivation makes is a `RefusedError`, raised and never
written here: each caller says it its own way (#2496). A lint writes
it as a finding and is red; a fixer prints it under its task's name,
writes nothing and exits 0, because what the fixer cannot write is its
lint's to report. A `REUSE.toml` that does not parse, or an annotation
that does not decode, is a file the caller cannot read, so it stays a
finding here.
"""

import pathlib

from belt import findings, tracked
from belt.decoded import (
    UndecodableError,
    as_array,
    as_object,
    is_strings,
    load_text,
    load_toml,
)

DECLARE = "say which is the project's in .badge-states: 'licence <SPDX expression>'"


class RefusedError(Exception):
    """A derivation refused: the message, then its detail lines."""

    def __init__(self, message: str, *detail: str) -> None:
        """Hold the refusal its caller says."""
        super().__init__(message)
        self.message = message
        self.detail = detail

    def said(self, task: str) -> str:
        """Write the refusal as a fixer says it, under the task's name.

        Returns:
            The message's line, then each detail line indented.

        """
        return "".join([
            f"{task}: {self.message}\n",
            *(f"  {d}\n" for d in self.detail),
        ])


def expressions(config: dict[str, object]) -> list[str]:
    """Collect each distinct licence expression the annotations name.

    `SPDX-License-Identifier` may be one string or a list of them.

    Returns:
        The expressions, sorted, each once.

    Raises:
        UndecodableError: an annotation is not that shape, naming where.

    """
    found: set[str] = set()
    annotations = as_array(config.get("annotations", []), "annotations")
    for index, item in enumerate(annotations):
        where = f"annotations[{index}]"
        value = as_object(item, where).get("SPDX-License-Identifier", [])
        if isinstance(value, str):
            found.add(value)
        elif is_strings(value):
            found.update(value)
        else:
            msg = (
                f"{where}.SPDX-License-Identifier is not a string or a list of strings"
            )
            raise UndecodableError(msg)
    return sorted(found)


def declared(states: str) -> str:
    """Read the `licence` line of a `.badge-states` file.

    Returns:
        The rest of the first `licence` line, or "" when there is none.

    """
    for line in states.splitlines():
        key, _, rest = line.strip().partition(" ")
        if key == "licence":
            return rest.strip()
    return ""


def decide(names: list[str], declaration: str) -> str:
    """Choose the project's expression.

    Returns:
        The expression, "" for none.

    Raises:
        RefusedError: the declaration names an expression REUSE.toml
            does not, or REUSE.toml names several and none is declared.

    """
    if declaration:
        if declaration in names:
            return declaration
        msg = (
            f".badge-states declares licence {declaration},"
            " and REUSE.toml names no such expression:"
        )
        raise RefusedError(msg, *names)
    if len(names) > 1:
        msg = "REUSE.toml names several licence expressions:"
        raise RefusedError(msg, *names, DECLARE)
    return names[0] if names else ""


def reuse() -> dict[str, object] | None:
    """Read the working directory's REUSE.toml.

    Returns:
        Its top-level table, or None when it does not parse, which is
        reported as a finding.

    """
    try:
        return load_toml(pathlib.Path("REUSE.toml").read_bytes())
    except UndecodableError as error:
        findings.finding("", f"REUSE.toml does not parse: {error}")
        return None


def licence(config: dict[str, object]) -> str:
    """Decide the project's licence expression from REUSE.toml's table.

    A refusal is `decide`'s RefusedError, passed to the caller to say.

    Returns:
        The expression; "" when REUSE.toml names none.

    Raises:
        findings.RefusedError: an annotation does not decode, in the
            reader's words, REUSE.toml its subject (#2690).

    """
    try:
        names = expressions(config)
    except UndecodableError as error:
        raise findings.RefusedError(str(error), subject="REUSE.toml") from error
    # A declaration counts when the repository tracks it (#2013); the
    # tree is the working directory's, whatever GIT_DIR a hook carries.
    states = pathlib.Path(".badge-states")
    tracked_states = tracked.has(str(states), root=pathlib.Path.cwd())
    declaration = declared(load_text(states.read_bytes())) if tracked_states else ""
    return decide(names, declaration)
