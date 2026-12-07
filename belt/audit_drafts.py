"""Every draft release org-wide explains itself, or the walk says which.

    belt audit-drafts

The walk of `audit:drafts` (#597, #604; a package command since #2191).
The task keeps the canon-only guard and calls this; the identity guard
is the whole guard (#738): the probe, the org listing and each repo's
releases are the inputs, nothing in the tree, so this leg has no
required input to red on. It needs GITHUB_REPOSITORY_OWNER (the org it
walks, #579) and GITHUB_REPOSITORY (the repository it probes from):
Actions sets both; a local run exports them.

THE VISIBILITY PROBE, and it is the whole reason this walk can be
trusted (#604). GitHub serves draft releases only to identities it
considers entitled to them: a token without that entitlement gets a 200
and a list with every draft silently removed, indistinguishable from a
clean org, the exact "reads nothing, reports clean" shape #240/#310
exist to refuse.

The first version of this guard asserted `.permissions.push` per repo
before believing any listing. Right instinct, wrong measurement: on the
first dispatch (run 32393697805) the assert passed on all four repos
and GitHub still served none of the thirty-two drafts that existed,
because draft visibility is not what that permission bit expresses for
a fine-grained token. The general statement, and the reason no
permission object is read here any more: **no permission bit is a
proof of visibility. The only honest measurement of "can this token see
drafts" is seeing a draft.**

So the walk makes one. It creates an ephemeral draft in the repository
it runs from, asserts that draft comes back in the same release LISTING
the walk believes (never a direct read by id: a direct read succeeds
for tokens the listing filters, which would prove the wrong thing), and
deletes it. Visibility is proven by construction for the token in hand:
no org literal, no sentinel draft that decays the day someone deletes
it. The probe spends the same token the listing spends: probing with a
stronger one would prove a capability nobody uses.

What the probe proves is the grant of ONE token, which is the whole
contract: slsa.yml wires the org-wide fine-grained AUDIT_TOKEN, whose
permissions are uniform across its repository selection. A token whose
capability varies per repository (`github.token`, push-capable in its
own repo and nowhere else) is out of contract, and slsa.yml says so at
the wiring.

THE FINDING is "unexplained", never "present": a draft is a legitimate
state for as long as a release is in flight, and a rehearsal leaves one
deliberately and forever. Both write belt/release/record_draft.py's
marker at the moment their reason is known, so what is left over a day
on (the org's staleness grace, #310 finding 1) is exactly the residue
nobody can classify by looking.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import os
import shutil
import time
from dataclasses import dataclass

from belt import decoded, findings
from belt.release import forge
from belt.release.record_draft import MARKER

TASK = "audit:drafts"
# The org's staleness grace (#310 finding 1), in seconds.
GRACE = 86400
DAY = 86400
# Read-after-write hygiene, not a retry that papers over a refusal: a
# token that cannot see drafts never sees the probe, however often it
# asks.
ATTEMPTS = 3
PAUSE = 2.0
# Annotated at CREATION, not afterwards: if the delete fails, the
# residue has to explain itself the moment it exists, or this walk's
# own leftovers become the unexplained drafts it reports.
PROBE_BODY = f"""{MARKER} audit-probe -->
**`audit:drafts` visibility probe — safe to delete.**

This draft was created by `audit:drafts` to prove that the token running
the audit can actually see draft releases, and should have been deleted
seconds later. It is here because the delete failed; the run that created
it went red saying so. Nothing was tagged and nothing was published.
"""


class BlindError(RuntimeError):
    """The walk cannot trust what it would read.

    `reason` is the reader's refusal, which the caller's finding
    carries; None when the forge refused the read, or the finding is
    already written.
    """

    def __init__(self, reason: str | None = None) -> None:
        """Hold why a reader refused what was read."""
        super().__init__()
        self.reason = reason

    def said(self) -> list[str]:
        """Give the reader's refusal as a finding's lines.

        Returns:
            The reason, or nothing when there is none.

        """
        return [] if self.reason is None else [self.reason]


@dataclass(frozen=True)
class Release:
    """One release of a listing, as far as the walk reads it."""

    tag: str
    draft: bool
    created: int
    recorded: bool


def listed(endpoint: str) -> list[dict[str, object]]:
    """Read every page of a forge listing, whole.

    Read whole, never piped into a reader that closes early: `gh
    --paginate` dies on SIGPIPE (the audit:source-vsa lesson).

    Returns:
        The listing's objects, every page's, in order.

    Raises:
        BlindError: the listing errored or is not a list of objects:
            unreadable is never clean.

    """
    done = forge.gh("api", endpoint, "--paginate", "--slurp")
    if done.returncode != 0:
        raise BlindError
    try:
        pages = decoded.as_array(decoded.load_json(done.stdout), endpoint)
        return [
            decoded.as_object(item, endpoint)
            for page in pages
            for item in decoded.as_array(page, endpoint)
        ]
    except decoded.UndecodableError as err:
        raise BlindError(str(err)) from None


def releases(repo: str) -> list[Release]:
    """Read a repository's releases.

    Returns:
        Each release: its tag, whether it is a draft, when it was
        created (seconds since the epoch) and whether its body carries
        a record.

    Raises:
        BlindError: the listing could not be read.

    """
    endpoint = f"repos/{repo}/releases"
    found: list[Release] = []
    for item in listed(endpoint):
        try:
            created = dt.datetime.fromisoformat(
                decoded.as_str(item.get("created_at"), endpoint)
            )
            body = item.get("body")
            found.append(
                Release(
                    tag=decoded.as_str(item.get("tag_name"), endpoint),
                    draft=item.get("draft") is True,
                    created=int(created.timestamp()),
                    recorded=body is not None
                    and MARKER in decoded.as_str(body, endpoint),
                )
            )
        except (decoded.UndecodableError, ValueError) as err:
            raise BlindError(str(err)) from None
    return found


def sighted(repo: str, tag: str) -> bool:
    """Look for the probe in the release listing, pausing between asks.

    A listing that cannot be read is no sighting.

    Returns:
        True once the listing returns the probe as a draft.

    """
    for attempt in range(ATTEMPTS):
        with contextlib.suppress(BlindError):
            if any(r.draft and r.tag == tag for r in releases(repo)):
                return True
        if attempt < ATTEMPTS - 1:
            time.sleep(PAUSE)
    return False


def probe(repo: str, stamp: str) -> None:
    """Prove the token can see drafts by making one and seeing it.

    Cleanup runs on both paths and neither swallows the other: a blind
    token still leaves a probe to delete, and the blindness is the more
    important of the two findings, so it is the one reported first.

    Raises:
        BlindError: the probe could not be made, was not seen, or could
            not be deleted; the finding is written.

    """
    # Not v-prefixed, deliberately: nothing here creates a tag (a
    # draft's tag is only cut at publish), but a name no `v*` trigger or
    # ruleset could ever match keeps that true by inspection.
    tag = f"audit-visibility-probe-{stamp}-{os.getpid()}"
    try:
        made = forge.api(
            f"create the visibility probe in {repo}",
            f"repos/{repo}/releases",
            "-X",
            "POST",
            "-f",
            f"tag_name={tag}",
            "-f",
            "name=audit:drafts visibility probe",
            "-f",
            f"body={PROBE_BODY}",
            "-F",
            "draft=true",
            "--jq",
            ".id",
        )
    except forge.RefusedError as refused:
        refused.write()
        findings.finding(
            "",
            "draft visibility is unproven, so no listing is believed and no count"
            " is reported. A number from a blind token is worse than no number.",
            [
                "The token needs Contents: read and write on the audited repositories",
                "— read to see drafts at all, write to make the one that proves it.",
                "slsa.yml carries the environment-scoped AUDIT_TOKEN for this.",
            ],
        )
        raise BlindError from None
    seen = sighted(repo, tag)
    delete = f"repos/{repo}/releases/{made}"
    deleted = forge.quietly("-X", "DELETE", delete)
    by_hand = f"  gh api -X DELETE {delete}"
    if not seen:
        hand = (
            []
            if deleted
            else [
                "The probe draft could not be deleted either — remove it by hand:",
                by_hand,
            ]
        )
        findings.finding(
            "",
            "this token cannot see draft releases.",
            [
                f"The probe draft {repo}@{tag} was created and GitHub's own",
                (
                    "release listing did not return it — the listing is being filtered,"
                    " and"
                ),
                "an empty listing from a filtered token is indistinguishable from a",
                "clean org (#604). Refusing to report a count nobody could trust.",
                (
                    "Fix the token grant (Contents: read on every audited repository),"
                    " not"
                ),
                "this check: no permission bit is a proof of visibility, so there is",
                "nothing here to loosen.",
                *hand,
            ],
        )
        raise BlindError
    if not deleted:
        findings.finding(
            "",
            "could not delete the visibility probe",
            [
                f"{repo}@{tag} (release id {made}).",
                "It carries a draft-record marker, so it will not be reported as",
                "unexplained residue — but residue is what it is. Delete it:",
                by_hand,
            ],
        )
        raise BlindError


def walked(repos: list[dict[str, object]], owner: str) -> list[str]:
    """Name the repositories of an org listing the walk covers.

    Returns:
        The names, not archived and not forks, in the listing's order.

    Raises:
        BlindError: an entry has no name, the reader's refusal its
            reason.

    """
    try:
        return [
            decoded.as_str(r.get("name"), owner)
            for r in repos
            if r.get("archived") is not True and r.get("fork") is not True
        ]
    except decoded.UndecodableError as err:
        raise BlindError(str(err)) from None


def population(owner: str) -> list[str]:
    """Name the org's repositories the walk covers: not archived, not forks.

    Returns:
        The repository names, as the org listing orders them.

    Raises:
        BlindError: the listing could not be read, or named none.

    """
    try:
        names = walked(listed(f"orgs/{owner}/repos"), owner)
    except BlindError as err:
        findings.finding(
            "",
            "could not enumerate the org's repositories — no population, no audit",
            err.said(),
        )
        raise BlindError from None
    if not names:
        findings.finding(
            "",
            "the org listing named zero repositories — the walk is broken, not the org",
        )
        raise BlindError
    return names


def listing(owner: str, name: str) -> list[Release] | None:
    """Read one repository's releases for the walk.

    Returns:
        Its releases, or None when the listing could not be read, after
        the finding naming it.

    """
    try:
        return releases(f"{owner}/{name}")
    except BlindError as err:
        findings.finding(
            "",
            f"could not list {name}'s releases — unreadable is never clean",
            err.said(),
        )
        return None


def walk(owner: str, probe_repo: str, now: dt.datetime) -> int:
    """Prove visibility, then judge every draft in the org.

    Every repository is judged, so one unreadable listing names
    itself and the drafts of the others are still reported.

    Returns:
        The exit status: 1 on any draft past the grace with no record,
        or on anything the walk could not read.

    """
    try:
        probe(probe_repo, now.strftime("%Y%m%d%H%M%S"))
        names = population(owner)
    except BlindError:
        return 1
    epoch = int(now.timestamp())
    listings = {name: listing(owner, name) for name in names}
    unexplained: list[str] = []
    drafts = recorded = young = 0
    for name, found in listings.items():
        if found is None:
            continue
        for release in found:
            if not release.draft:
                continue
            drafts += 1
            if release.recorded:
                recorded += 1
            elif release.created >= epoch - GRACE:
                # In flight, or too fresh to judge. Not a finding.
                young += 1
            else:
                age = (epoch - release.created) // DAY
                unexplained.append(
                    f"{name}@{release.tag} — draft for {age}d, no draft-record"
                )
    walked = len(names)
    if unexplained:
        findings.finding(
            "",
            f"{walked} repo(s) walked,"
            f" {len(unexplained)} draft(s) that explain nothing:",
            [
                *unexplained,
                (
                    "a draft nobody can classify by looking is why this check exists"
                    " (#597)."
                ),
                "Record it — do not delete it: the draft is the only artifact of a",
                "failed attempt other than run logs, which expire at 90 days.",
                f"  REPO={owner}/<repo> TAG=<vX.Y.Z> KIND=burn \\",
                "    RUN_URL=<the run that burned it> \\",
                '    "${ORG_PYTHON}" -I "${ORG_CANON_DIR}/belt" record-draft',
            ],
        )
    if None in listings.values() or unexplained:
        return 1
    print(
        f"{TASK}: visibility proven in {probe_repo}, {walked} repo(s) walked,"
        f" {drafts} draft(s): {recorded} recorded, {young} in flight",
        flush=True,
    )
    return 0


def main(argv: list[str]) -> int:
    """Run the walk for the org and repository the environment names.

    Each missing input is named, all of them in one run.

    Returns:
        The exit status.

    """
    argparse.ArgumentParser(
        prog="belt audit-drafts", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    gh = shutil.which("gh")
    if gh is None:
        findings.finding("", "gh missing")
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER")
    if not owner:
        findings.finding(
            "",
            "GITHUB_REPOSITORY_OWNER: audit:drafts walks an org the environment"
            " names (#579) — Actions sets it; a local run exports it",
        )
    probe_repo = os.environ.get("GITHUB_REPOSITORY")
    if not probe_repo:
        findings.finding(
            "",
            "cannot name the repository this audit runs from, so there is"
            " nowhere to prove draft visibility. Refusing to judge unproven.",
            ["GITHUB_REPOSITORY: Actions sets it; a local run exports it"],
        )
    if gh is None or not owner or not probe_repo:
        return 1
    return walk(owner, probe_repo, dt.datetime.now(dt.UTC))
