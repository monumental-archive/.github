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

A refusal the derivation makes is an `UnderivedError`, a kind of
`findings.RefusedError` raised and never written here (#2496, #2706):
a lint lets it go, and the launcher writes it as a finding, red; a
fixer catches it, prints its `said()`, writes nothing and exits 0,
because what the fixer cannot write is its lint's to report. A
`REUSE.toml` that does not parse, or an annotation that does not
decode, is a file the caller cannot read: a plain refusal, red in
either half.
"""

import pathlib
import re

from belt import findings, tracked
from belt.decoded import (
    UndecodableError,
    as_array,
    as_object,
    is_strings,
    text_file,
    toml_file,
)

DECLARE = "say which is the project's in .badge-states: 'licence <SPDX expression>'"


class UnderivedError(findings.RefusedError):
    """A derivation refused: what a fixer says and leaves to its lint (#2496).

    The kind a fixer tells from a file it cannot read, which is red in
    either half (#2706, C item 5).
    """


def expressions(config: dict[str, object]) -> list[str]:
    """Collect every licence expression the annotations name.

    `SPDX-License-Identifier` may be one string or a list of them. The
    one reader of the annotations: lint:licence's texts are read from
    it too (belt/licence_texts.py).

    Returns:
        The expressions, in annotation order.

    Raises:
        UndecodableError: an annotation is not that shape, naming where.

    """
    found: list[str] = []
    annotations = as_array(config.get("annotations", []), "annotations")
    for index, item in enumerate(annotations):
        where = f"annotations[{index}]"
        value = as_object(item, where).get("SPDX-License-Identifier", [])
        if isinstance(value, str):
            found.append(value)
        elif is_strings(value):
            found.extend(value)
        else:
            raise UndecodableError(
                f"{where}.SPDX-License-Identifier is not a string or a list of strings"
            )
    return found


def licensees(expression: str) -> list[str]:
    """Split an SPDX expression into the licences it joins.

    A licence keeps its `WITH` exception, as an allow list names one:
    `belt.licence_texts.identifiers` is the reader that parts the two.

    Returns:
        Each licence, in the expression's order.

    """
    joined: list[str] = re.split(r"\s+(?:AND|OR)\s+", expression, flags=re.IGNORECASE)
    return [licence.strip("() ") for licence in joined]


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
        UnderivedError: the declaration names an expression REUSE.toml
            does not, or REUSE.toml names several and none is declared.

    """
    if declaration:
        if declaration in names:
            return declaration
        raise UnderivedError(
            f".badge-states declares licence {declaration},"
            " and REUSE.toml names no such expression:",
            names,
        )
    if len(names) > 1:
        raise UnderivedError(
            "REUSE.toml names several licence expressions:", [*names, DECLARE]
        )
    return names[0] if names else ""


def reuse() -> dict[str, object]:
    """Read the working directory's REUSE.toml.

    Returns:
        Its top-level table.

    """
    return toml_file(pathlib.Path("REUSE.toml"))


def licence(config: dict[str, object]) -> str:
    """Decide the project's licence expression from REUSE.toml's table.

    `decide`'s UnderivedError is the caller's to say.

    Returns:
        The expression; "" when REUSE.toml names none.

    Raises:
        findings.RefusedError: an annotation does not decode, in the
            reader's words, REUSE.toml its subject (#2690).

    """
    try:
        names = sorted(set(expressions(config)))
    except UndecodableError as error:
        raise findings.RefusedError(str(error), subject="REUSE.toml") from error
    # A declaration counts when the repository tracks it (#2013); the
    # tree is the working directory's, whatever GIT_DIR a hook carries.
    states = pathlib.Path(".badge-states")
    tracked_states = tracked.has(str(states), root=pathlib.Path.cwd())
    declaration = declared(text_file(states)) if tracked_states else ""
    return decide(names, declaration)
