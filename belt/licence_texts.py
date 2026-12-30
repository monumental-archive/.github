"""lint:licence: the tree carries its licence, and its texts (#214, #1589).

A tree that tracks no file is skipped. Every repository carries its
own licence: with no tracked `LICENSE`, `LICENSE.*` or `LICENSES/*`
(outside `vendor/`) the default is all rights reserved, the opposite
of the intent, and the lint is red (#214).

The rest is the half of licensing a machine can hold (#1589). Every SPDX
identifier a tracked `REUSE.toml` uses, in any annotation, must have
its text tracked at `LICENSES/<id>.txt`. A missing one is red by name,
with the file that named it. An `OR` or `AND` expression needs every
text it names, and the identifier after `WITH` is an exception whose
text REUSE keeps in `LICENSES/` too.

Which licence a file is under is review's question: nothing in a
fixture's bytes says where it came from, so the rule that a copied
fixture carries its source's declaration is CONTRIBUTING.md's. What
this holds is that the declaration the tree makes can be read in full.

It also refuses the scaffold's `<SPDX expression>` placeholder, the
check `lint:licence` made before this helper existed (#214), and a
REUSE.toml that does not parse.

Reads the tracked paths outside `vendor/` from git (#1986), so an
untracked licence text never satisfies it, and reads each tracked
`REUSE.toml` from the working directory; its annotations are read as
fix:badges and fix:citation read them (belt/project_licence.py).
Stdlib and offline. Exits 1 with every finding on stderr, 0 with the
ok line.
"""

import argparse
import pathlib
import re

from belt import findings, tracked, workflow_command
from belt.decoded import UndecodableError, load_toml
from belt.project_licence import expressions
from belt.skipped import skipped
from belt.typed_std import required

PLACEHOLDER = "<SPDX expression>"
# Vendored code carries its own licence, never the tree's.
VENDOR = ":!vendor/**"
# Where a tree carries its licence, from its top: never under vendor/.
LICENCES = ("LICENSE", "LICENSE.*", "LICENSES/*")

# Operators, matched in either case as SPDX 2.3 allows; parentheses and
# whitespace separate the rest. What remains is an identifier.
OPERATORS = frozenset({"AND", "OR", "WITH"})
TOKEN = re.compile(r"[^\s()]+")


def identifiers(expression: str) -> list[str]:
    """Split an SPDX expression into the identifiers it names.

    A trailing `+` (or-later) is the operator on the identifier before
    it, so `GPL-2.0+` needs `GPL-2.0`'s text.

    Returns:
        Each identifier once, in order of first appearance.

    """
    found: list[str] = []
    for found_token in TOKEN.finditer(expression):
        token = required(found_token)
        if token.upper() in OPERATORS:
            continue
        name = token.removesuffix("+")
        if name and name not in found:
            found.append(name)
    return found


def judged(root: pathlib.Path, path: str, texts: set[str]) -> list[str]:
    """Check one tracked REUSE.toml against the tracked texts.

    Returns:
        One message per defect in it; empty when it is whole.

    """
    source = root / path
    try:
        text = source.read_bytes()
    except OSError as error:
        return [f"{path} cannot be read: {error.strerror}"]
    if PLACEHOLDER.encode() in text:
        return [
            (
                f"{path} still carries the scaffold's {PLACEHOLDER} "
                "placeholder — pick the licence (#214)"
            )
        ]
    try:
        config = load_toml(text)
    except UndecodableError as error:
        return [f"{path} does not parse: {error}"]
    try:
        declared = expressions(config)
    except UndecodableError as error:
        return [f"{path}: {error}"]
    named: list[str] = []
    for expression in declared:
        named.extend(i for i in identifiers(expression) if i not in named)
    return [
        f"{path} names {name}, and LICENSES/{name}.txt is not tracked"
        for name in named
        if name not in texts
    ]


def missing(root: pathlib.Path, listed: list[str]) -> list[str]:
    """Check every tracked REUSE.toml under root against tracked texts.

    Returns:
        One message per defect; empty when the tree is whole.

    """
    texts = {
        path.removeprefix("LICENSES/").removesuffix(".txt")
        for path in listed
        if path.startswith("LICENSES/") and path.endswith(".txt")
    }
    return [
        message
        for path in listed
        if pathlib.PurePosixPath(path).name == "REUSE.toml"
        for message in judged(root, path, texts)
    ]


def main(argv: list[str]) -> int:
    """Judge the tree's licence and its texts.

    Returns:
        0, after the skip line or the ok line.

    Raises:
        findings.RefusedError: no licence is tracked.
        ExceptionGroup: of a findings.RefusedError per defect.

    """
    argparse.ArgumentParser(
        prog="belt licence-texts",
        description="Judge the tree's licence and its texts",
    ).parse_args(argv)
    here = pathlib.Path.cwd()
    if not tracked.tracked(root=here):
        return skipped("no tracked files")
    if not tracked.tracked(*LICENCES, root=here):
        raise findings.RefusedError(
            "no tracked LICENSE or LICENSES/ — every repo carries its own licence"
            " (#214)",
            [
                (
                    "with no licence the default is all rights reserved, the opposite"
                    " of the intent"
                )
            ],
        )
    out = missing(here, tracked.tracked(VENDOR, root=here))
    if out:
        raise ExceptionGroup(
            "lint:licence is red", [findings.RefusedError(m) for m in out]
        )
    workflow_command.say("lint:licence: ok")
    return 0
