"""audit:citations: every org release and run URL docs/ cites resolves (#349).

S2's cheap leg: the docs cited "lab v0.19.1, which it blocked" for a
tag that never existed, and the error survived two audits because
checking a citation meant a human resolving it by hand (finding 2).
This resolves every citation of an org release in docs/ against the
live org, so a fabricated or mistyped one is a red Monday.

The citation form, and why a bare `vX.Y.Z` is not walked, is written
beside the task in the belt's config and in CONTRIBUTING.md. An
org-record citation names its repository beside its version:

  `.github@v1.24.1`, `monumental-archive/stele@v0.2.2`,
  stele v0.16.0, or a `.../releases/tag/vX.Y.Z` URL.

Each resolves against THAT repository's tags. Every Actions run URL
docs/ cites must answer the API.

docs/ is the input, read from git (#2013): git tracks no directory, so
a docs/ with nothing tracked under it is missing, and a docs/ holding no
tracked markdown reds too. Resolving zero citations out of zero
documents is the "read nothing, report clean" shape (#738), and so is
walking fewer than git holds: a document gone from the working tree is
red by name (#3704).

Network: the org listing and each run through `gh`, each repository's
tags through `git ls-remote`. A tag listing that fails reads as no
tags, so its citations red by name.

A tree that tracks no `security/identity.toml` is not the canon, and
the audit skips there by name.

Usage: belt citations, in the canon's top, with GITHUB_REPOSITORY_OWNER
set. Exit 0 with one summary line or the skip, 1 with every finding.
Stdlib only.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
from pathlib import Path
from typing import Protocol

from belt import decoded, findings, pinned, tracked, workflow_command
from belt.skipped import skipped

IDENTITY = "security/identity.toml"
VERSION = r"v[0-9]+\.[0-9]+\.[0-9]+"
# Where a name or the host may begin: never right after a character that
# would make it the end of a longer one.
INSIDE = r"(?<![A-Za-z0-9._-])"
HOST = r"(?<![A-Za-z0-9-])github\.com"
TAG_REF = re.compile(r"refs/tags/(v[0-9][0-9.]*)$")
OWNER_UNSET = (
    "GITHUB_REPOSITORY_OWNER: audit:citations walks an org the environment"
    " names (#579) — Actions sets it; a local run exports it"
)


class Reads(Protocol):
    """What the audit asks the live org."""

    def org_repos(self, owner: str) -> list[str] | None:
        """List the org's repositories, or None when they cannot be."""
        ...

    def repo_tags(self, owner: str, repo: str) -> set[str]:
        """List one repository's release tags."""
        ...

    def run_resolves(self, owner: str, repo: str, run_id: str) -> bool:
        """Say whether one Actions run answers."""
        ...


class Network:
    """The live reads, one method each, so a row can stand them in.

    An answer that is not UTF-8 is `decoded`'s refusal.
    """

    @staticmethod
    def org_repos(owner: str) -> list[str] | None:
        """List the org's repositories through gh.

        Returns:
            Their names, or None when gh could not list them.

        """
        done = subprocess.run(
            [
                pinned.tool("gh"),
                "api",
                f"orgs/{owner}/repos",
                "--paginate",
                "--jq",
                ".[].name",
            ],
            capture_output=True,
        )
        if done.returncode != 0:
            return None
        listed = decoded.lines(decoded.load_text(done.stdout))
        return [line for line in listed if line]

    @staticmethod
    def repo_tags(owner: str, repo: str) -> set[str]:
        """List one repository's release tags; a failed listing is none.

        Returns:
            The `v*` tag names.

        """
        url = f"https://github.com/{owner}/{repo}"
        done = subprocess.run(
            ["git", "ls-remote", "--tags", url, "v[0-9]*"],
            capture_output=True,
        )
        listed = decoded.lines(decoded.load_text(done.stdout))
        found = (TAG_REF.search(line) for line in listed)
        return {m.group(1) for m in found if m is not None}

    @staticmethod
    def run_resolves(owner: str, repo: str, run_id: str) -> bool:
        """Ask the API for one Actions run.

        Returns:
            True when it answers.

        """
        endpoint = f"repos/{owner}/{repo}/actions/runs/{run_id}"
        done = subprocess.run(
            [pinned.tool("gh"), "api", endpoint, "--jq", ".id"], capture_output=True
        )
        return done.returncode == 0


def alternation(repos: list[str]) -> str:
    """Join live repository names into one regex alternation.

    In any order: a name that prefixes another cannot win the shorter
    match, since every pattern then needs a character no name holds
    (`@`, a space, `/`), and the regex backtracks to the longer name.
    No literal list of repos in the belt: an imported repo is walked the
    Monday it exists.

    Returns:
        The alternation, each name escaped.

    """
    return "|".join(re.escape(name) for name in repos)


def cited_pairs(texts: list[str], owner: str, names: str) -> list[tuple[str, str]]:
    """Collect every org release the documents cite, as (repo, version).

    Both forms, `repo@vX.Y.Z` (owner-qualified or not, or a space for
    the `@`) and a releases/tag URL, normalise to one pair. A name that
    only ends a longer one, or that another owner qualifies, is no
    citation of this org's.

    Returns:
        The distinct pairs, sorted.

    """
    org = re.escape(owner)
    cited = re.compile(rf"{INSIDE}(?:{org}/|(?<!/))({names})[@ ]({VERSION})")
    linked = re.compile(rf"{HOST}/{org}/({names})/releases/tag/({VERSION})")
    pairs: set[tuple[str, str]] = set()
    for text in texts:
        for pattern in (cited, linked):
            pairs.update((m.group(1), m.group(2)) for m in pattern.finditer(text))
    return sorted(pairs)


def cited_runs(texts: list[str], owner: str) -> list[str]:
    """Collect every Actions run URL the documents cite.

    Returns:
        The distinct `github.com/<owner>/<repo>/actions/runs/<id>`, sorted.

    """
    org = re.escape(owner)
    run = re.compile(rf"{HOST}/{org}/[A-Za-z0-9._-]+/actions/runs/[0-9]+")
    return sorted({m.group(0) for text in texts for m in run.finditer(text)})


def undocumented(top: Path) -> findings.RefusedError:
    """Say why docs/ holds no tracked markdown.

    Returns:
        The refusal: docs/ is missing, or none of its files is markdown.

    """
    if not tracked.tracked("docs", root=top):
        return findings.RefusedError(
            "on the canon, and the input this leg walks is missing: docs/",
            ["a canon-only audit reds on a missing input, never skips (#738)."],
        )
    return findings.RefusedError(
        "on the canon, and docs/ holds no tracked markdown —",
        ["there is nothing to resolve, so there is nothing to report clean (#738)."],
    )


def unresolved(
    net: Reads, owner: str, repos: list[str], texts: list[str]
) -> tuple[list[str], int, int]:
    """Resolve every citation against the live org.

    Returns:
        One line per citation that resolves to nothing, and the counts
        of release citations and run URLs walked.

    """
    pairs = cited_pairs(texts, owner, alternation(repos))
    tags = {repo: net.repo_tags(owner, repo) for repo in {r for r, _ in pairs}}
    fail = [
        f"cited in docs/ as an org release, but no such tag in {repo}: {ver}"
        for repo, ver in pairs
        if ver not in tags[repo]
    ]
    runs = cited_runs(texts, owner)
    for url in runs:
        parts = url.split("/")
        if not net.run_resolves(owner, parts[2], parts[5]):
            fail.append(f"run URL cited in docs/ does not resolve: https://{url}")
    return fail, len(pairs), len(runs)


def started(top: Path, net: Reads | None) -> tuple[list[str], Reads, str]:
    """Read docs/ and reach the org the environment names.

    Every input that is missing is said, all at once (#2706): docs/, each
    document that cannot be read, `gh`, the owner.

    Returns:
        The text of each tracked markdown file under docs/, the reads and
        the owner.

    Raises:
        ExceptionGroup: of a findings.RefusedError per missing input.

    """
    docs = tracked.tracked("docs/*.md", root=top)
    missing = [] if docs else [undocumented(top)]
    texts: list[str] = []
    for doc in docs:
        try:
            texts.append((top / doc).read_bytes().decode(errors="replace"))
        except OSError as err:
            said = f"cannot be read: {err.strerror}"
            missing.append(findings.RefusedError(said, subject=doc))
    if net is None:
        missing += pinned.missing("gh")
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER")
    if owner and not missing:
        return texts, net or Network(), owner
    if not owner:
        missing.append(findings.RefusedError(OWNER_UNSET))
    raise ExceptionGroup("audit:citations cannot start", missing)


def main(argv: list[str], *, net: Reads | None = None, top: Path | None = None) -> int:
    """Resolve docs/'s citations.

    Returns:
        0 when every citation resolves, or off the canon.

    Raises:
        findings.RefusedError: the org cannot be walked, or a citation
            resolves to nothing.

    """
    argparse.ArgumentParser(
        prog="belt citations", description="Resolve docs/'s citations"
    ).parse_args(argv)
    top = top or Path.cwd()
    if not tracked.has(IDENTITY, root=top):
        return skipped(f"no tracked {IDENTITY}, not the canon")
    texts, net, owner = started(top, net)
    repos = net.org_repos(owner)
    if repos is None:
        raise findings.RefusedError(
            "could not enumerate org repos — nothing was resolved"
        )
    if not repos:
        raise findings.RefusedError(
            "the org listing named zero repositories — the walk is",
            ["broken, not the docs, and nothing was resolved"],
        )
    fail, releases, runs = unresolved(net, owner, repos, texts)
    if fail:
        raise findings.RefusedError(
            "citations that resolve to nothing:",
            [
                *fail,
                "a citation is a claim about the record — correct the document",
                "or the record, never leave them disagreeing (#349 finding 2)",
            ],
        )
    workflow_command.say(
        f"audit:citations: {len(texts)} doc(s) walked, {releases} org release"
        f" citation(s) and {runs} run URL(s) all resolve"
    )
    return 0
