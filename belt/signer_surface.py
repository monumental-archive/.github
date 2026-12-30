"""Reconcile the signer's live allowlist with the declared surface (#349 S5).

    belt signer-surface

The org signer's `sign.yml` holds the enforcement: a case statement
whose URL-shaped arms are the predicate types it will sign beyond its
default build-provenance mode. `security/signing-surface.toml` is the
declaration, one `[[surface]]` row per type naming the caller that
requires it. This reads the LIVE signer file through `gh api` and the
canon's tracked callers, and reds on three different defects:

- an allowlist arm with no declared row (undeclared capability);
- a declared row missing from the allowlist (its caller is about to
  break);
- a declared row whose caller is gone, or no longer requests the type
  (dead capability: #349 finding 6's shape, now a Monday red).

Canon-only: a tree that tracks no identity declaration is not the
canon, and is skipped; on the canon a missing input is red by name,
never a skip (#738). A read that fails is said and is red: a leg that
cannot read the signer must not report agreement or drift. Every input
that cannot be read is a refusal of its own, all of them together, and
every disagreement is one refusal's lines (#2706).
"""

import argparse
import re
import subprocess
from pathlib import Path

from belt import (
    decoded,
    findings,
    identity,
    pinned,
    tracked,
    typed_std,
    workflow_command,
    workflow_yaml,
)
from belt.publish_stub import inner
from belt.skipped import skipped

TAG = "audit:signer-surface"
SURFACE = "security/signing-surface.toml"

# The allowlist arms: URL-shaped case patterns, each alone at the head
# of its own indented line, closed by the case statement's `)`.
ARM = re.compile(r"^[ \t]+(https://[^)]+)\)", re.MULTILINE)


def gh_raw(workflow: str) -> str:
    """Read the signer's workflow file, raw, through `gh api`.

    Returns:
        The file's text.

    Raises:
        findings.RefusedError: gh could not read it, or it is not UTF-8.

    """
    # The last `/.github/` is the workflow's: a repository named `.github`
    # holds its workflows at `<owner>/.github/.github/workflows/`.
    repo, _, path = workflow.rpartition("/.github/")
    result = subprocess.run(
        [
            pinned.tool("gh"),
            "api",
            f"repos/{repo}/contents/.github/{path}",
            "-H",
            "Accept: application/vnd.github.raw",
        ],
        capture_output=True,
    )
    if result.returncode != 0:
        raise findings.RefusedError(
            "could not read the signer's sign.yml — no comparison was made"
        )
    try:
        return decoded.load_text(result.stdout)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"could not read the signer's sign.yml: {err} — no comparison was made"
        ) from None


def allowlist(signer: str) -> set[str]:
    """Find the allowlist arms in the signer's text.

    Returns:
        The predicate types its case statement accepts.

    """
    return {typed_std.required(m, 1) for m in ARM.finditer(signer)}


def declared(table: dict[str, object]) -> list[tuple[str, str]]:
    """Read the declaration's rows.

    Returns:
        (type, caller) for each `[[surface]]` row, in file order. A row
        that is not a table with a string type and caller is decoded's
        refusal naming the row.

    """
    rows: list[tuple[str, str]] = []
    for i, raw in enumerate(decoded.as_array(table.get("surface", []), "surface")):
        where = f"surface[{i}]"
        row = decoded.as_object(raw, where)
        rows.append((
            decoded.as_str(row.get("type"), f"{where}.type"),
            decoded.as_str(row.get("caller"), f"{where}.caller"),
        ))
    return rows


def requested(caller: str) -> list[object]:
    """Read the predicate types a caller asks for.

    Returns:
        The `predicate-type` in the `with` of each job and step that uses
        a workflow or an action, None for one that names none.

    """
    return [
        inner(used.holder, "with").get("predicate-type")
        for used in workflow_yaml.uses(caller)
    ]


def disagreements(live: set[str], rows: list[tuple[str, str]]) -> list[str]:
    """Compare the allowlist, the declaration and the callers.

    Returns:
        One line per disagreement; empty when they agree.

    """
    types = {t for t, _ in rows}
    fail = [f"allowlist arm has no declared row: {t}" for t in sorted(live - types)]
    fail.extend(
        f"declared type is not on the signer's allowlist: {t}"
        for t in sorted(types - live)
    )
    for t, caller in rows:
        if not tracked.has(caller):
            fail.append(f"declared caller does not exist: {caller} (for {t})")
        elif t not in requested(caller):
            fail.append(
                f"declared caller {caller} does not request {t} — dead capability"
            )
    if not rows:
        fail.append(
            "signing-surface.toml declares no rows — an empty declaration"
            " declares nothing"
        )
    return fail


def declaration() -> list[tuple[str, str]]:
    """Read the declaration's rows, tracked on the canon.

    Returns:
        (type, caller) for each `[[surface]]` row, in file order.

    Raises:
        findings.RefusedError: it is not tracked: on the canon a missing
            input is red, never a skip (#738); or decoded's refusal of
            it, naming the row.

    """
    if not tracked.has(SURFACE):
        raise findings.RefusedError(
            f"on the canon, and the input this leg reads is missing: {SURFACE}",
            (
                "the declaration is one half of the reconciliation, so without it",
                "there is nothing to compare the signer against; a canon-only audit",
                "reds on a missing input, never skips (#738).",
            ),
        )
    return declared(decoded.toml_file(Path(SURFACE)))


def judge() -> int:
    """Read the inputs and reconcile them.

    The declaration and the signer are read independently, so each one
    that cannot be read (missing, malformed, no gh, no identity, a
    failed read) is its own refusal, all raised together.

    Returns:
        0 when the surface, the signer and the callers agree.

    Raises:
        ExceptionGroup: a `findings.RefusedError` per input that cannot
            be read.
        findings.RefusedError: they disagree, each disagreement a line.

    """
    refused: list[findings.RefusedError] = []
    rows: list[tuple[str, str]] | None = None
    try:
        rows = declaration()
    except findings.RefusedError as err:
        refused.append(err)
    no_gh = pinned.missing("gh")
    refused += no_gh
    live: set[str] | None = None
    try:
        workflow = identity.field("signer-workflow")
    except identity.IdentityError as err:
        refused.append(err)
    else:
        if not no_gh:
            try:
                live = allowlist(gh_raw(workflow))
            except findings.RefusedError as err:
                refused.append(err)
    # Each input left unread added its refusal.
    if rows is None or live is None:
        raise ExceptionGroup("an input cannot be read", refused)
    fail = disagreements(live, rows)
    if fail:
        raise findings.RefusedError(
            "the surface and its callers disagree:",
            (
                *fail,
                "reconcile security/signing-surface.toml with the signer's case",
                "statement and the callers' predicate-type lines (#349 S5)",
            ),
        )
    workflow_command.say(
        f"{TAG}: {len(rows)} declared type(s), allowlist and callers agree"
    )
    return 0


def main(argv: list[str]) -> int:
    """Reconcile the signer's allowlist, the declaration and its callers.

    Returns:
        0 when they agree, or off the canon.

    """
    argparse.ArgumentParser(
        prog="belt signer-surface", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not identity.is_canon():
        return skipped(f"no tracked {identity.DECLARATION}, not the canon")
    return judge()
