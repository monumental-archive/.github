"""Print the project's licence expression, the one both derivations state.

`fix:badges` renders it on the licence shield and `fix:citation` writes
it into CITATION.cff. Both read it here, so the two cannot disagree
(#1589).

`REUSE.toml`'s annotations name every expression the tree's files are
under. Where they all name one, that is the project's licence. Where
they name several (the canon's own 0BSD beside edtf's MIT OR Apache-2.0
on the fixtures copied from it), nothing here can know which is the
project's, so the repository says so once in `.badge-states` as
`licence <SPDX expression>`, and that line must name an expression
`REUSE.toml` declares: a licence no file is under is not the project's.

Usage: `belt project-licence <caller>`, run in the repository root
(`fix:badges`; `belt citation` calls `licence` in process). The caller
prefixes each message. Prints the expression and exits 0; prints
nothing and exits 0 when `REUSE.toml` names none, which each caller
reports in its own words; exits 1 with the reason on stderr otherwise.

A refusal the derivation makes is a `RefusedError`, raised and never
written here: each caller says it its own way (#2496). A lint, and
this command, write it as a finding and are red; a fixer prints it
under its task's name, writes nothing and exits 0, because what the
fixer cannot write is its lint's to report. A `REUSE.toml` that does
not parse, or an annotation that does not decode, is a file the
caller cannot read, so it stays a finding here.
"""

import argparse
import pathlib

from belt import findings, tracked
from belt.decoded import UndecodableError, as_array, as_object, is_strings, load_toml

DECLARE = "  say which is the project's in .badge-states: 'licence <SPDX expression>'"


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


def decide(caller: str, names: list[str], declaration: str) -> tuple[str, list[str]]:
    """Choose the project's expression.

    Returns:
        The expression ("" for none), and the error lines (empty when
        the choice stands).

    """
    listed = [f"  {name}" for name in names]
    if declaration:
        if declaration in names:
            return declaration, []
        head = (
            f"{caller}: .badge-states declares licence {declaration},"
            " and REUSE.toml names no such expression:"
        )
        return "", [head, *listed]
    if len(names) > 1:
        return "", [
            f"{caller}: REUSE.toml names several licence expressions:",
            *listed,
            DECLARE,
        ]
    return (names[0] if names else ""), []


def reuse() -> dict[str, object] | None:
    """Read the working directory's REUSE.toml.

    Returns:
        Its top-level table, or None when it does not parse, which is
        reported as a finding.

    """
    try:
        return load_toml(pathlib.Path("REUSE.toml").read_text(encoding="utf-8"))
    except UndecodableError as error:
        findings.finding("", f"REUSE.toml does not parse: {error}")
        return None


def licence(caller: str, config: dict[str, object]) -> str | None:
    """Decide the project's licence expression from REUSE.toml's table.

    Returns:
        The expression ("" when REUSE.toml names none), or None when an
        annotation does not decode, written as a finding.

    Raises:
        RefusedError: the expressions leave the choice undecided.

    """
    try:
        names = expressions(config)
    except UndecodableError as error:
        findings.finding("REUSE.toml", str(error))
        return None
    # A declaration counts when the repository tracks it (#2013); the
    # tree is the working directory's, whatever GIT_DIR a hook carries.
    states = pathlib.Path(".badge-states")
    tracked_states = tracked.has(str(states), root=pathlib.Path.cwd())
    text = states.read_text(encoding="utf-8") if tracked_states else ""
    choice, errors = decide(caller, names, declared(text))
    if errors:
        head, *rest = errors
        raise RefusedError(
            head.removeprefix(f"{caller}: "),
            *(line.removeprefix("  ") for line in rest),
        )
    return choice


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    caller: str


def main(argv: list[str]) -> int:
    """Print the project's licence expression for the caller.

    Returns:
        A process exit status.

    """
    parser = argparse.ArgumentParser(
        prog="belt project-licence",
        description="Print the project's licence expression for the caller",
    )
    parser.add_argument("caller")
    args = parser.parse_args(argv, namespace=Args())
    config = reuse()
    try:
        choice = None if config is None else licence(args.caller, config)
    except RefusedError as refusal:
        findings.finding("", refusal.message, refusal.detail)
        return 1
    if choice is None:
        return 1
    if choice:
        print(choice)
    return 0
