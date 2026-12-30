"""The one reader of the canon identity declaration (#579).

    belt identity FIELD

prints one field of the canon tree's `security/identity.toml`. A task
whose correctness depends on a canon fact (the canon's own
coordinates, the trusted signer ref, the shield endpoints) reads it
here, from a body as `"$(… belt identity owner)"` and from the package
as `field("owner")`, instead of restating it inline, so the belt holds
one statement of each fact and the tasks cannot disagree about what a
field means (the share-the-definition rule).

Fails closed with the field named: an identity the reader cannot
produce is a refusal, never a default or a silent skip (#568). The
refusal is `IdentityError`, a kind of `findings.RefusedError`: the
launcher writes it as the finding, and the status is 1 (#2706).
A command that needs the canon's `owner/repo` reads `repository()`.
A command that runs in the canon alone asks `is_canon()`: a tree that
tracks the declaration is the canon (#738), asked of git, never the
directory (#2013).
"""

import argparse
from typing import TYPE_CHECKING

from belt import decoded, findings, tracked, workflow_command
from belt.tree import ROOT

if TYPE_CHECKING:
    from pathlib import Path


# The declaration's place in a canon tree.
DECLARATION = "security/identity.toml"


class IdentityError(findings.RefusedError):
    """The declaration cannot produce a field; the text says why.

    A kind of the one refusal (#2706): uncaught, it is the launcher's
    finding; a command that goes on without the identity catches it by
    this name.
    """


def declaration(canon: Path | None = None) -> Path:
    """Name the declaration in a canon tree.

    Returns:
        `<canon>/security/identity.toml`, belt/tree.py's `ROOT` unless a
        tree is handed in.

    """
    return (ROOT if canon is None else canon) / DECLARATION


def field(name: str, canon: Path | None = None) -> str:
    """Read one field of the declaration, in `canon` or the package's tree.

    Returns:
        The field's value.

    Raises:
        IdentityError: no declaration, a declaration that is not TOML,
            or no string under the name.

    """
    path = declaration(canon)
    try:
        table = decoded.toml_file(path)
    except decoded.AbsentError:
        raise IdentityError(
            f"{path} missing — a tree carrying the belt owes the identity"
            " declaration (#579)"
        ) from None
    except decoded.UndecodableError as err:
        raise IdentityError(str(err), subject=err.subject) from None
    value = table.get(name)
    if not isinstance(value, str) or not value:
        raise IdentityError(
            f"field '{name}' missing from {path} — declare it; a task never"
            " defaults an identity (#579)"
        )
    return value


def repository(canon: Path | None = None) -> str:
    """Name the canon's repository, from its `owner` and `repo` fields.

    A field that cannot be read is `field`'s refusal, as `field` says it.

    Returns:
        `<owner>/<repo>`, each half a declared, non-empty string.

    """
    return f"{field('owner', canon)}/{field('repo', canon)}"


def is_canon() -> bool:
    """Say whether the working directory's tree is the canon (#738).

    Returns:
        True when git tracks the declaration there.

    """
    return tracked.has(DECLARATION)


class Args(argparse.Namespace):
    """The argument, typed as the parser declares it."""

    field: str


def main(argv: list[str]) -> int:
    """Print one field of the declaration.

    Returns:
        0 with the value on stdout; `field`'s refusal when it cannot.

    """
    parser = argparse.ArgumentParser(
        prog="belt identity", description="Print one field of the canon identity"
    )
    parser.add_argument("field", help="a key of security/identity.toml")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    workflow_command.value(f"{field(args.field)}\n")
    return 0
