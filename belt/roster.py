"""Reconcile the org listing a token returned against the roster, by NAME.

The one comparison behind two guards: `belt repo-baseline` and
`belt org-pins` (#680). Both walk every repository the token lists, and
a token that sees fewer repositories than exist makes that walk exit 0
with nothing checked (#290 finding 7), so each guard must know the
population before it trusts the listing. It used to know it as a
hand-written count beside the roster that already names every member,
and a mismatch said "edit the constant": the reflex that hides an
unseen repository, and two offsetting errors (one missing, one extra)
passed it. The names are compared instead, and each difference is red
with its name and the action it owes. No message here tells the reader
to edit a number; there is no number.

The roster is `.population.repositories[].repo` in
slsa/assert-policy.json, the canon's file. An import edits it and
nothing else. Each caller calls `reconcile` in process; the finding
names the caller's task.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from belt import decoded, findings, tracked

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

ROSTER = "slsa/assert-policy.json"
# Equal sets; a difference, each named; a roster that cannot be read,
# which is a refusal and never a fallback to trusting the listing.
EQUAL = 0
DIFFERENT = 1
REFUSED = 2


class RosterError(Exception):
    """The roster cannot be read; the message and detail say why."""

    def __init__(self, message: str, *detail: str) -> None:
        """Keep the finding's message and its detail lines."""
        super().__init__(message)
        self.message = message
        self.detail = detail


def members(root: Path, roster: str = ROSTER) -> set[str]:
    """Read the names the roster lists.

    Returns:
        Each `.population.repositories[].repo`.

    Raises:
        RosterError: the roster is untracked, unreadable, or names none.

    """
    if not tracked.has(roster, root):
        msg = f"no roster at {roster} — the population is named there, and"
        raise RosterError(
            msg, "without it an unseen repository cannot be told from a clean one."
        )
    try:
        policy = decoded.as_object(
            decoded.load_json((root / roster).read_bytes()), "the policy"
        )
        population = decoded.as_object(policy.get("population"), "population")
        listed = decoded.as_array(population.get("repositories"), "repositories")
        names = {
            decoded.as_str(decoded.as_object(member, "a member").get("repo"), "repo")
            for member in listed
        }
    except OSError, decoded.UndecodableError:
        msg = f"{roster} has no readable .population.repositories[].repo"
        raise RosterError(msg) from None
    if not names:
        msg = f"{roster} names no repositories — an empty roster"
        raise RosterError(msg, "reconciles against nothing.")
    return names


def reconcile(listing: Iterable[str], root: Path, roster: str = ROSTER) -> int:
    """Compare the token's listing with the roster in `root`, by name.

    A blank name in the listing is no name.

    Returns:
        EQUAL when the sets are equal; DIFFERENT with every difference
        named; REFUSED when the roster cannot be read.

    """
    try:
        named = members(root, roster)
    except RosterError as err:
        findings.finding("", err.message, err.detail)
        return REFUSED
    seen = {name for name in listing if name.strip()}
    for repo in sorted(seen - named):
        findings.finding(
            repo,
            "in the org, not in the roster — add it to the roster or remove the"
            " repository",
        )
    for repo in sorted(named - seen):
        findings.finding(
            repo,
            "in the roster, not visible to this token — an unseen repository is"
            " unchecked, not clean",
        )
    return EQUAL if seen == named else DIFFERENT
