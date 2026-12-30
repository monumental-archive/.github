r"""audit:org-pins: every org repository's canon references, checked from the canon.

    belt org-pins

The vantage half of #310 finding 1 (the task's file has the history). It
runs in the canon only: a tree that does not track
security/identity.toml is a skip, said so (#738, #2706). The org is
named by `GITHUB_REPOSITORY_OWNER` (#579), the canon by
`identity.repository()`. What the walk needs and cannot have, gh, the
token, the org or the canon, is refused together, each part said
(#2706). The walk:

1. the canon's `v*` tags, in `sort -V` order; none is a skip, by name;
   tags that cannot be listed, and an org that cannot be, are refused
   together;
2. the org's listing, reconciled BY NAME against the roster
   (belt/roster.py, #680), so a token that sees fewer repositories than
   exist is red, never a quieter run;
3. each repository cloned shallow, and its canon references extracted
   by belt/canon_lag.py;
4. a clone that fails is CANNOT_JUDGE about the token (#692); a YAML
   file the reader refuses is a finding naming it, and the walk goes on
   without that repository's references (#3482); a clone with no
   reference is a finding about the repository, a reference behind the
   latest tag red only once the earliest newer tag is over 24 hours
   old, measured by belt/canon_lag.py (#310 finding 1); an
   age that cannot be measured is red too, a finding of its own that
   names the lookup that failed, never an age (#2321).

Every git read carries GH_TOKEN as an `http.extraheader` in the
ENVIRONMENT (git's GIT_CONFIG_COUNT channel): the token never reaches
argv, a config file, or a clone's remote.

Exit 0 with one line, or the post-release window's three; 1 with every
finding; the roster's refusal, 2, when the roster cannot be read.
"""

from __future__ import annotations

import argparse
import base64
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    canon_lag,
    decoded,
    findings,
    identity,
    pinned,
    roster,
    version_order,
    workflow_command,
)
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Mapping

TASK = "audit:org-pins"


def authenticated(token: str) -> dict[str, str]:
    """Give git the token as a github.com extraheader, in the environment only.

    The token is the environment's, so its bytes are what the environment
    holds, UTF-8 or not.

    Returns:
        The process's environment with the header added.

    """
    basic = base64.b64encode(os.fsencode(f"x-access-token:{token}")).decode()
    return {
        **os.environ,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
    }


@dataclass
class Walk:
    """The org's references against the canon's latest tag."""

    canon: str
    tags: list[str]
    env: dict[str, str]
    total: int = 0
    # Each reference behind the latest tag: `<repo>/<file>` and its version.
    stale: list[tuple[str, str]] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    # Each repository with a file the reader refuses: its name, the
    # file and the reader's words.
    refused: list[tuple[str, Path, str]] = field(default_factory=list)

    @property
    def latest(self) -> str:
        """The canon's newest tag."""
        return self.tags[-1]

    def claims(self, repo: str, tree: Path) -> list[tuple[str, str]]:
        """Extract a clone's canon references.

        Returns:
            `<repo>/<file>` and the version of every reference, file by
            file in git's order.

        """
        return [
            (f"{repo}/{name}", v) for name, v in canon_lag.references(self.canon, tree)
        ]

    def visit(self, owner: str, repo: str) -> None:
        """Clone one repository and judge its references."""
        with tempfile.TemporaryDirectory() as tmp:
            url = f"https://github.com/{owner}/{repo}.git"
            clone = ["git", "clone", "-q", "--depth", "1", url, tmp]
            if canon_lag.run(clone, self.env).status:
                self.unreadable.append(repo)
                return
            try:
                claims = self.claims(repo, Path(tmp))
            except findings.RefusedError as refused:
                file = Path(refused.subject).relative_to(tmp)
                self.refused.append((repo, file, str(refused)))
                return
        if not claims:
            self.failed.append(f"{repo}(no canon references)")
            return
        self.total += len(claims)
        self.stale += [(where, v) for where, v in claims if v != self.latest]

    def graced(self, repos: int) -> None:
        """Judge the stale references by the age of the tag that left them behind.

        belt/canon_lag.py's measurement (#310 finding 1), version by
        version: red past 24h, listing only the references measured past
        it. An age not measured is a finding of its own, with why (#2321):
        unknown fails closed, and is never said as over 24h. Inside the
        post-release window nothing is a finding, and the window is said.
        """
        versions = sorted({v for _, v in self.stale}, key=version_order.key)
        each = {
            v: canon_lag.measure(self.canon, self.tags, {v}, self.env) for v in versions
        }
        past = {v for v, measured in each.items() if measured.past}
        unmeasured = [u for measured in each.values() for u in measured.unmeasured]
        if not past and not unmeasured:
            oldest = max(measured.oldest for measured in each.values())
            stale = "".join(f" {where}:{v}" for where, v in self.stale)
            workflow_command.say(
                f"{TASK}: post-release window — canon at {self.latest}, {self.total}"
                f" references across {repos} repos, stale for"
                f" {oldest // canon_lag.HOUR}h:{stale}"
            )
            workflow_command.say(
                "  hosted Renovate polls roughly hourly; the bump lands in one bot"
            )
            workflow_command.say("  cycle (#227, #310). Red only past the 24h grace.")
            return
        if past:
            behind = "".join(f" {where}:{v}" for where, v in self.stale if v in past)
            findings.finding(
                "",
                f"references behind canon {self.latest} for over 24h:{behind}",
                [
                    "Renovate should have bumped these within one bot cycle — check",
                    "that repo's Renovate dashboard and default.json's first-party",
                    "rules before bumping by hand (#133, #290, #310).",
                ],
            )
        if unmeasured:
            findings.finding(
                "",
                "staleness not measured for:" + "".join(f" {u}" for u in unmeasured),
                [
                    "no duration was measured — re-run before concluding anything",
                    "about Renovate.",
                ],
            )

    def report(self, repos: int) -> None:
        """Say what the walk found: its findings, or one line for none."""
        before = findings.written()
        if self.unreadable:
            findings.finding(
                "",
                "CANNOT_JUDGE — the token could not read:"
                + "".join(f" {r}" for r in self.unreadable),
                [
                    "This is a statement about the credential, NOT a finding against",
                    "those repositories: the walk never saw them, so it knows nothing",
                    "about their canon references. Red because unknown is not clean",
                    "(#266). Grant the token Contents: read on every member of the",
                    "population — a private member needs it (#692).",
                ],
            )
        for repo, file, words in self.refused:
            findings.finding(
                f"{repo}/{file}",
                words,
                [
                    f"No canon reference of {repo} was judged in this run.",
                    "lint:canon-pins refuses the file there too (#3482).",
                ],
            )
        if self.failed:
            findings.finding(
                "",
                "cloned clean and carry no canon reference:"
                + "".join(f" {r}" for r in self.failed),
                [
                    "Every org repo pins the canon by construction (scaffold/), so",
                    "zero references means the repo — or this extraction — is broken.",
                ],
            )
        if self.stale:
            self.graced(repos)
        elif findings.written() == before:
            workflow_command.say(
                f"{TASK}: {self.total} canon references across {repos} repos,"
                f" all at {self.latest}"
            )


def tagged(canon: str, env: Mapping[str, str]) -> list[str]:
    """Read the canon's release tags, belt/canon_lag.py's listing.

    Returns:
        The `v*` tags, oldest first; none for a canon never released.

    Raises:
        findings.RefusedError: git cannot list them: that is not an
            empty listing.

    """
    tags = canon_lag.canon_tags(canon, env)
    if tags is None:
        raise findings.RefusedError(
            f"could not list the tags of https://github.com/{canon}"
        )
    return tags


def listing(owner: str, env: Mapping[str, str]) -> list[str]:
    """Read the org's repository names.

    Returns:
        The names.

    Raises:
        findings.RefusedError: they cannot be listed, or the listing is
            not pages of named repositories.

    """
    endpoint = f"orgs/{owner}/repos"
    done = canon_lag.run(
        [pinned.tool("gh"), "api", endpoint, "--paginate", "--slurp"], env
    )
    if done.status:
        raise findings.RefusedError(
            f"{endpoint} could not be listed (gh exit {done.status})"
        )
    try:
        return [
            decoded.as_str(decoded.as_object(r, "a repository").get("name"), "name")
            for page in decoded.as_array(decoded.load_json(done.out), "the pages")
            for r in decoded.as_array(page, "a page")
        ]
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"{endpoint} is unreadable: {err}") from err


@dataclass(frozen=True)
class Setting:
    """What the walk starts from: the token, the org and the canon."""

    token: str
    owner: str
    canon: str


def setting() -> Setting:
    """Read what the walk needs before it starts.

    Returns:
        The setting.

    Raises:
        ExceptionGroup: each part that is missing, a `findings.RefusedError`
            apiece, in the order gh, the token, the org, the canon.

    """
    missing = pinned.missing("gh")
    if not os.environ.get("GH_TOKEN"):
        missing.append(
            findings.RefusedError(
                "GH_TOKEN is unset — CANNOT_JUDGE. This walk lists,",
                [
                    "clones and reads tags for every member of the population, and a",
                    "private member is invisible without a credential. A tokenless run",
                    "would clone what it can and print the rest as findings against",
                    "repositories it never saw (#692).",
                ],
            )
        )
    if not os.environ.get("GITHUB_REPOSITORY_OWNER"):
        missing.append(
            findings.RefusedError(
                "GITHUB_REPOSITORY_OWNER unset — audit:org-pins walks an org the"
                " environment names (#579) — Actions sets it; a local run exports it"
            )
        )
    try:
        canon = identity.repository()
    except identity.IdentityError as err:
        raise ExceptionGroup("what the walk needs", [*missing, err]) from None
    if missing:
        raise ExceptionGroup("what the walk needs", missing)
    return Setting(os.environ["GH_TOKEN"], os.environ["GITHUB_REPOSITORY_OWNER"], canon)


def main(argv: list[str]) -> int:
    """Walk the org's canon references from the canon.

    Returns:
        0 when every reference is current or inside the grace, the canon
        has no tags, or the tree is not the canon; 2 when the roster is
        refused. What the walk finds is a finding, which the launcher
        ends 1.

    Raises:
        ExceptionGroup: what the walk needs is missing (`setting`), or the
            tags and the org's listing, either or both, cannot be read.

    """
    argparse.ArgumentParser(
        prog="belt org-pins",
        description="Check every org repository's canon references from the canon",
    ).parse_args(argv)
    if not identity.is_canon():
        return skipped(f"no tracked {identity.DECLARATION}, not the canon")
    given = setting()
    env = authenticated(given.token)
    unread: list[findings.RefusedError] = []
    tags: list[str] | None = None
    try:
        tags = tagged(given.canon, env)
    except findings.RefusedError as refused:
        unread.append(refused)
    else:
        if not tags:
            return skipped("canon has no tags")
    repos: list[str] | None = None
    try:
        repos = listing(given.owner, env)
    except findings.RefusedError as refused:
        unread.append(refused)
    # Each listing left unread added its refusal.
    if tags is None or repos is None:
        raise ExceptionGroup("the tags or the org cannot be read", unread)
    status = roster.reconcile(repos, Path.cwd())
    if status:
        return status
    walk = Walk(given.canon, tags, env)
    for repo in repos:
        walk.visit(given.owner, repo)
    walk.report(len(repos))
    return 0
