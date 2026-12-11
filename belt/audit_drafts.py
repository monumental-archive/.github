"""Every draft release org-wide explains itself, or the walk says which.

    belt audit-drafts

The walk of `audit:drafts` (#597, #604; a package command since #2191),
and its canon-only guard (#2706): a tree that tracks no
security/identity.toml is not the canon and skips. The identity guard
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

from belt import decoded, findings, tracked
from belt.release import forge
from belt.release.record_draft import MARKER
from belt.skipped import skipped

TASK = "audit:drafts"
IDENTITY = "security/identity.toml"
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
        findings.RefusedError: the listing errored (gh's own words on
            stderr above) or is not a list of objects: unreadable is
            never clean.

    """
    argv = ("api", endpoint, "--paginate", "--slurp")
    done = forge.gh(*argv)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"gh {' '.join(argv)} exited {done.returncode}", status=done.returncode
        )
    pages = decoded.as_array(decoded.load_json(done.stdout), endpoint)
    return [
        decoded.as_object(item, endpoint)
        for page in pages
        for item in decoded.as_array(page, endpoint)
    ]


def releases(repo: str) -> list[Release]:
    """Read a repository's releases.

    Returns:
        Each release: its tag, whether it is a draft, when it was
        created (seconds since the epoch) and whether its body carries
        a record.

    Raises:
        findings.RefusedError: the listing could not be read, or a
            creation time is no ISO 8601 time, in the reader's words.

    """
    endpoint = f"repos/{repo}/releases"
    found: list[Release] = []
    for item in listed(endpoint):
        stamp = decoded.as_str(item.get("created_at"), endpoint)
        try:
            created = dt.datetime.fromisoformat(stamp)
        except ValueError as err:
            raise findings.RefusedError(str(err)) from None
        body = item.get("body")
        found.append(
            Release(
                tag=decoded.as_str(item.get("tag_name"), endpoint),
                draft=item.get("draft") is True,
                created=int(created.timestamp()),
                recorded=body is not None and MARKER in decoded.as_str(body, endpoint),
            )
        )
    return found


def sighted(repo: str, tag: str) -> bool:
    """Look for the probe in the release listing, pausing between asks.

    A listing that cannot be read is no sighting.

    Returns:
        True once the listing returns the probe as a draft.

    """
    for attempt in range(ATTEMPTS):
        with contextlib.suppress(findings.RefusedError):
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
        ExceptionGroup: the probe could not be made, the forge's refusal
            then that visibility is unproven.
        findings.RefusedError: the probe was not seen, or could not be
            deleted.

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
        unproven = findings.RefusedError(
            "draft visibility is unproven, so no listing is believed and no count"
            " is reported. A number from a blind token is worse than no number.",
            [
                "The token needs Contents: read and write on the audited repositories",
                "— read to see drafts at all, write to make the one that proves it.",
                "slsa.yml carries the environment-scoped AUDIT_TOKEN for this.",
            ],
        )
        raise ExceptionGroup("the visibility probe", [refused, unproven]) from None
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
        raise findings.RefusedError(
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
    if not deleted:
        raise findings.RefusedError(
            "could not delete the visibility probe",
            [
                f"{repo}@{tag} (release id {made}).",
                "It carries a draft-record marker, so it will not be reported as",
                "unexplained residue — but residue is what it is. Delete it:",
                by_hand,
            ],
        )


def walked(repos: list[dict[str, object]], owner: str) -> list[str]:
    """Name the repositories of an org listing the walk covers.

    An entry with no name is the reader's refusal.

    Returns:
        The names, not archived and not forks, in the listing's order.

    """
    return [
        decoded.as_str(r.get("name"), owner)
        for r in repos
        if r.get("archived") is not True and r.get("fork") is not True
    ]


def population(owner: str) -> list[str]:
    """Name the org's repositories the walk covers: not archived, not forks.

    Returns:
        The repository names, as the org listing orders them.

    Raises:
        findings.RefusedError: the listing could not be read, or named
            none.

    """
    try:
        names = walked(listed(f"orgs/{owner}/repos"), owner)
    except findings.RefusedError as err:
        raise findings.RefusedError(
            "could not enumerate the org's repositories — no population, no audit",
            [str(err)],
        ) from None
    if not names:
        raise findings.RefusedError(
            "the org listing named zero repositories — the walk is broken, not the org"
        )
    return names


def listing(owner: str, name: str) -> list[Release]:
    """Read one repository's releases for the walk.

    Returns:
        Its releases.

    Raises:
        findings.RefusedError: the listing could not be read, naming
            the repository.

    """
    try:
        return releases(f"{owner}/{name}")
    except findings.RefusedError as err:
        raise findings.RefusedError(
            f"could not list {name}'s releases — unreadable is never clean",
            [str(err)],
        ) from err


def walk(owner: str, probe_repo: str, now: dt.datetime) -> int:
    """Prove visibility, then judge every draft in the org.

    Every repository is judged, so one unreadable listing is written
    as its finding and the drafts of the others are still reported.

    Returns:
        The exit status: 1 on any draft past the grace with no record,
        or on a listing the walk could not read. Unproven visibility,
        or a population that could not be read, is a refusal that ends
        the command at the launcher.

    """
    probe(probe_repo, now.strftime("%Y%m%d%H%M%S"))
    names = population(owner)
    epoch = int(now.timestamp())
    listings: dict[str, list[Release]] = {}
    unreadable = False
    for name in names:
        try:
            listings[name] = listing(owner, name)
        except findings.RefusedError as refused:
            refused.write()
            unreadable = True
    unexplained: list[str] = []
    drafts = recorded = young = 0
    for name, found in listings.items():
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
                '    "${ORG_PYTHON}" -I "${ORG_CANON_DIR}" record-draft',
            ],
        )
    if unreadable or unexplained:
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
        The exit status; 0 with the skip line outside the canon.

    Raises:
        ExceptionGroup: an input is missing, one refusal for each.

    """
    argparse.ArgumentParser(
        prog="belt audit-drafts", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not tracked.has(IDENTITY):
        return skipped(f"no tracked {IDENTITY}, not the canon")
    missing: list[findings.RefusedError] = []
    if shutil.which("gh") is None:
        missing.append(findings.RefusedError("gh missing"))
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "")
    if not owner:
        missing.append(
            findings.RefusedError(
                "GITHUB_REPOSITORY_OWNER: audit:drafts walks an org the environment"
                " names (#579) — Actions sets it; a local run exports it"
            )
        )
    probe_repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not probe_repo:
        missing.append(
            findings.RefusedError(
                "cannot name the repository this audit runs from, so there is"
                " nowhere to prove draft visibility. Refusing to judge unproven.",
                ["GITHUB_REPOSITORY: Actions sets it; a local run exports it"],
            )
        )
    if missing:
        raise ExceptionGroup("the walk's inputs", missing)
    return walk(owner, probe_repo, dt.datetime.now(dt.UTC))
