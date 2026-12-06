"""The one reader of the canon identity declaration (#579).

    belt identity FIELD

prints one field of `${ORG_CANON_DIR}/security/identity.toml`. A task
whose correctness depends on a canon fact (the canon's own
coordinates, the trusted signer ref, the shield endpoints) reads it
here, from a body as `"$(… belt identity owner)"` and from the package
as `field("owner")`, instead of restating it inline, so the belt holds
one statement of each fact and the tasks cannot disagree about what a
field means (the share-the-definition rule).

Fails closed with the field named: an identity the reader cannot
produce is a refusal, never a default or a silent skip (#568). The
refusal is a finding, and the status is 1.
"""

import argparse
import os
from pathlib import Path

from belt import decoded, findings

NO_BELT = (
    "ORG_CANON_DIR unset — no belt"
    " (CI: MISE_GLOBAL_CONFIG_FILE; local: lefthook run post-checkout)"
)


class IdentityError(Exception):
    """The declaration cannot produce a field; the text says why."""


def declaration(canon: Path | None = None) -> Path:
    """Name the declaration in a canon tree.

    Returns:
        `<canon>/security/identity.toml`, the tree ORG_CANON_DIR states
        unless one is handed in.

    Raises:
        IdentityError: no tree handed in, and ORG_CANON_DIR is unset or
            empty.

    """
    if canon is None:
        stated = os.environ.get("ORG_CANON_DIR")
        if not stated:
            raise IdentityError(NO_BELT)
        canon = Path(stated)
    return canon / "security" / "identity.toml"


def field(name: str, canon: Path | None = None) -> str:
    """Read one field of the declaration, in `canon` or ORG_CANON_DIR's tree.

    Returns:
        The field's value.

    Raises:
        IdentityError: no belt, no declaration, a declaration that is
            not TOML, or no string under the name.

    """
    path = declaration(canon)
    try:
        text = path.read_bytes()
    except FileNotFoundError:
        msg = (
            f"{path} missing — a tree carrying the belt owes the identity"
            " declaration (#579)"
        )
        raise IdentityError(msg) from None
    try:
        table = decoded.load_toml(text)
    except decoded.UndecodableError as err:
        msg = f"{path} is not TOML: {err}"
        raise IdentityError(msg) from None
    value = table.get(name)
    if not isinstance(value, str) or not value:
        msg = (
            f"field '{name}' missing from {path} — declare it; a task never"
            " defaults an identity (#579)"
        )
        raise IdentityError(msg)
    return value


class Args(argparse.Namespace):
    """The argument, typed as the parser declares it."""

    field: str


def main(argv: list[str]) -> int:
    """Print one field of the declaration.

    Returns:
        0 with the value on stdout; 1 with a finding when it cannot.

    """
    parser = argparse.ArgumentParser(
        prog="belt identity", description="Print one field of the canon identity"
    )
    parser.add_argument("field", help="a key of security/identity.toml")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    try:
        value = field(args.field)
    except IdentityError as err:
        findings.finding("", str(err))
        return 1
    print(value)
    return 0
