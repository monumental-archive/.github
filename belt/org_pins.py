r"""audit:org-pins: every org repository's canon references, checked from the canon.

    belt org-pins

The vantage half of #310 finding 1 (the task's comment in
mise/config.toml has the history). The org is named by
`GITHUB_REPOSITORY_OWNER` (#579), the canon by `belt identity`'s owner
and repo. The walk:

1. the canon's `v*` tags, in `sort -V` order; none is a skip, by name;
2. the org's listing, reconciled BY NAME against the roster
   (belt/roster.py, #680), so a token that sees fewer repositories than
   exist is red, never a quieter run;
3. each repository cloned shallow, and its canon references extracted
   with audit:canon-pins' patterns: in each tracked YAML file (vendor/
   aside), the `# vX.Y.Z` on a `uses: <canon>/` line not commented
   before the `uses:`, and, in a file naming `github.com/<canon>`,
   each version on a `ref: v…` line; in each tracked Renovate config,
   the `#vX.Y.Z` of a `github><canon>#` preset;
4. a clone that fails is CANNOT_JUDGE about the token (#692), a clone
   with no reference a finding about the repository, a reference
   behind the latest tag red only once the earliest newer tag is over
   24 hours old (#310 finding 1).

Every git read carries GH_TOKEN as an `http.extraheader` in the
ENVIRONMENT (git's GIT_CONFIG_COUNT channel): the token never reaches
argv, a config file, or a clone's remote.

Exit 0 with one line, or the post-release window's three; 1 with the
finding; the roster's refusal, 2, when the roster cannot be read.
"""

from __future__ import annotations

import argparse
import base64
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    belt_current,
    canon_pins,
    decoded,
    findings,
    identity,
    roster,
    tracked,
    typed_std,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

TASK = "audit:org-pins"
GRACE = 86400
HOUR = 3600
VERSION = r"v[0-9][0-9.]*"
TAG = re.compile(rf"refs/tags/({VERSION})$")
TAGGED = re.compile(VERSION)
COMMENTED = re.compile(rf"# {VERSION}")
REF = re.compile(rf"^{canon_pins.SPACE}*ref:{canon_pins.SPACE}*v[0-9]")
STAMP = "%Y-%m-%dT%H:%M:%SZ"
YAML = (":!vendor/**", "*.yml", "*.yaml")
RENOVATE = (":!vendor/**", "renovate.json", "*/renovate.json", ".github/renovate.json")


class Args(argparse.Namespace):
    """The command takes no argument."""


@dataclass(frozen=True)
class Done:
    """What one `git` or `gh` call gave: its status and standard output."""

    status: int
    out: str


def run(argv: Sequence[str], env: Mapping[str, str]) -> Done:
    """Run one `git` or `gh` call with `env`, its stderr the task's own.

    Returns:
        Its status and its standard output.

    """
    sys.stdout.flush()
    sys.stderr.flush()
    done = subprocess.run(
        [typed_std.on_path(argv[0], env), *argv[1:]],
        stdout=subprocess.PIPE,
        text=True,
        check=False,
        env=dict(env),
    )
    return Done(done.returncode, done.stdout)


def authenticated(token: str) -> dict[str, str]:
    """Give git the token as a github.com extraheader, in the environment only.

    Returns:
        The process's environment with the header added.

    """
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {
        **os.environ,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
    }


def matches(pattern: re.Pattern[str], text: str) -> list[str]:
    """List each text `pattern` matches in `text`, as `grep -o` prints them.

    Returns:
        The matched texts, in order.

    """
    return [text[m.start() : m.end()] for m in pattern.finditer(text)]


@dataclass
class Walk:
    """The org's references against the canon's latest tag."""

    canon: str
    tags: list[str]
    env: dict[str, str]
    total: int = 0
    stale: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)

    @property
    def latest(self) -> str:
        """The canon's newest tag."""
        return self.tags[-1]

    def claims(self, repo: str, tree: Path) -> list[str]:
        """Extract a clone's canon references, `<repo>/<file>:<version>` each.

        Returns:
            Every reference, file by file in git's order.

        """
        literal = re.escape(self.canon)
        pin = re.compile(rf"^[^#]*uses:{canon_pins.SPACE}*{literal}/")
        preset = re.compile(rf"github>{literal}#{VERSION}")
        found: list[str] = []
        for name in tracked.tracked(*YAML, root=tree):
            text = canon_pins.read(tree / name)
            lines = text.split("\n")
            found += [
                f"{repo}/{name}:{v.removeprefix('# ')}"
                for line in lines
                if pin.match(line)
                for v in matches(COMMENTED, line)
            ]
            if f"github.com/{self.canon}" in text:
                found += [
                    f"{repo}/{name}:{v}"
                    for line in lines
                    if REF.match(line)
                    for v in matches(TAGGED, line)
                ]
        for name in tracked.tracked(*RENOVATE, root=tree):
            text = canon_pins.read(tree / name)
            found += [
                f"{repo}/{name}:{v.rsplit('#', 1)[1]}" for v in matches(preset, text)
            ]
        return found

    def visit(self, owner: str, repo: str) -> None:
        """Clone one repository and judge its references."""
        with tempfile.TemporaryDirectory() as tmp:
            url = f"https://github.com/{owner}/{repo}.git"
            if run(["git", "clone", "-q", "--depth", "1", url, tmp], self.env).status:
                self.unreadable.append(repo)
                return
            claims = self.claims(repo, Path(tmp))
        if not claims:
            self.failed.append(f"{repo}(no canon references)")
            return
        self.total += len(claims)
        self.stale += [c for c in claims if c.rsplit(":", 1)[1] != self.latest]

    def age(self, tag: str) -> int | None:
        """Ask how long ago the commit `tag` names was committed.

        Returns:
            Whole seconds, or None when the read or its date fails.

        """
        done = run(["gh", "api", f"repos/{self.canon}/commits/{tag}"], self.env)
        if done.status:
            return None
        try:
            commit = decoded.as_object(decoded.load_json(done.out), "the commit")
            inner = decoded.as_object(commit.get("commit"), "commit")
            committer = decoded.as_object(inner.get("committer"), "committer")
            date = decoded.as_str(committer.get("date"), "date")
            stamp = datetime.strptime(date, STAMP).replace(tzinfo=UTC)
        except decoded.UndecodableError, ValueError:
            return None
        age = int(time.time() - stamp.timestamp())
        return age if age >= 0 else None

    def graced(self, repos: int) -> int:
        """Judge the stale references by the age of the tag that left them behind.

        The clock starts at the earliest tag newer than the stale
        reference (audit:canon-pins' grace, #310 finding 1); red only
        past 24h. Unknown age fails closed.

        Returns:
            0 inside the post-release window, 1 past it.

        """
        stale = "".join(f" {c}" for c in self.stale)
        red = False
        oldest = 0
        versions = {c.rsplit(":", 1)[1] for c in self.stale}
        for v in sorted(versions, key=belt_current.key):
            # A stale version is older than the latest, so a tag follows it.
            age = (
                self.age(self.tags[self.tags.index(v) + 1]) if v in self.tags else None
            )
            if age is None:
                red = True
                continue
            red = red or age >= GRACE
            oldest = max(oldest, age)
        if not red:
            print(
                f"{TASK}: post-release window — canon at {self.latest}, {self.total}"
                f" references across {repos} repos, stale for {oldest // HOUR}h:{stale}"
            )
            print("  hosted Renovate polls roughly hourly; the bump lands in one bot")
            print("  cycle (#227, #310). Red only past the 24h grace.")
            return 0
        findings.finding(
            "",
            f"references behind canon {self.latest} for over 24h:{stale}",
            [
                "Renovate should have bumped these within one bot cycle — check",
                "that repo's Renovate dashboard and default.json's first-party",
                "rules before bumping by hand (#133, #290, #310).",
            ],
        )
        return 1

    def report(self, repos: int) -> int:
        """Say what the walk found.

        Returns:
            0 when every reference is at the latest tag, or inside the
            grace; 1 otherwise.

        """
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
            return 1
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
            return 1
        if self.stale:
            return self.graced(repos)
        print(
            f"{TASK}: {self.total} canon references across {repos} repos,"
            f" all at {self.latest}"
        )
        return 0


def canon_tags(canon: str, env: Mapping[str, str]) -> list[str] | None:
    """List the canon's release tags, oldest first.

    Returns:
        Each `v*` tag in `sort -V` order, or None when git cannot list them.

    """
    done = run(
        ["git", "ls-remote", "--tags", f"https://github.com/{canon}", "v[0-9]*"], env
    )
    if done.status:
        return None
    found = [m.group(1) for line in done.out.splitlines() if (m := TAG.search(line))]
    return sorted(found, key=belt_current.key)


def listing(owner: str, env: Mapping[str, str]) -> list[str] | None:
    """Read the org's repository names.

    Returns:
        The names, or None when they cannot be read (said).

    """
    endpoint = f"orgs/{owner}/repos"
    done = run(["gh", "api", endpoint, "--paginate", "--slurp"], env)
    if done.status == 0:
        try:
            return [
                decoded.as_str(decoded.as_object(r, "a repository").get("name"), "name")
                for page in decoded.as_array(decoded.load_json(done.out), "the pages")
                for r in decoded.as_array(page, "a page")
            ]
        except decoded.UndecodableError as err:
            findings.finding("", f"{endpoint} is unreadable: {err}")
            return None
    findings.finding("", f"{endpoint} could not be listed (gh exit {done.status})")
    return None


@dataclass(frozen=True)
class Setting:
    """What the walk starts from: the token, the org and the canon."""

    token: str
    owner: str
    canon: str


def setting() -> Setting | None:
    """Read what the walk needs before it starts.

    Returns:
        The setting, or None when a part is missing (said).

    """
    if shutil.which("gh") is None:
        findings.finding("", "gh missing")
        return None
    token = os.environ.get("GH_TOKEN", "")
    if not token:
        findings.finding(
            "",
            "GH_TOKEN is unset — CANNOT_JUDGE. This walk lists,",
            [
                "clones and reads tags for every member of the population, and a",
                "private member is invisible without a credential. A tokenless run",
                "would clone what it can and print the rest as findings against",
                "repositories it never saw (#692).",
            ],
        )
        return None
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "")
    if not owner:
        findings.finding(
            "",
            "GITHUB_REPOSITORY_OWNER unset — audit:org-pins walks an org the"
            " environment names (#579) — Actions sets it; a local run exports it",
        )
        return None
    try:
        canon = f"{identity.field('owner')}/{identity.field('repo')}"
    except identity.IdentityError as err:
        findings.finding("", str(err))
        return None
    return Setting(token, owner, canon)


def main(argv: list[str]) -> int:
    """Walk the org's canon references from the canon.

    Returns:
        0 when every reference is current or inside the grace, or the
        canon has no tags; 1 on a finding; 2 when the roster is refused.

    """
    argparse.ArgumentParser(
        prog="belt org-pins",
        description="Check every org repository's canon references from the canon",
    ).parse_args(argv, namespace=Args())
    given = setting()
    if given is None:
        return 1
    env = authenticated(given.token)
    tags = canon_tags(given.canon, env)
    if tags is None:
        findings.finding(
            "", f"could not list the tags of https://github.com/{given.canon}"
        )
        return 1
    if not tags:
        print(f"{TASK}: canon has no tags, skipped")
        return 0
    repos = listing(given.owner, env)
    if repos is None:
        return 1
    status = roster.reconcile(repos, Path.cwd())
    if status:
        return status
    walk = Walk(given.canon, tags, env)
    for repo in repos:
        walk.visit(given.owner, repo)
    return walk.report(len(repos))
