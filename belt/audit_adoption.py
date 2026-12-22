"""Every org repository carries what its membership makes applicable.

    belt audit-adoption

The walk of `audit:adoption` (S7 of #349; a package command since
#2191), and its canon-only guard (#738, #2706): a tree that tracks no
security/identity.toml is not the canon and skips. It runs in the
canon's checkout with GITHUB_REPOSITORY_OWNER, GH_TOKEN and the belt's
env.

The POPULATION is stele's (`stele derive population`, #1379,
stele#388): the roster in slsa/policy.json, reconciled against
the org listing by name in both directions. The OBLIGATIONS are
derived per member by belt/adoption_population.py, never listed here,
so "does not apply" leaves no row behind (#693). This module walks
each member's `.github/workflows` and names every obligation no file
there meets and no dated row in security/adoption-optout.txt excuses.

Three reds, each its own finding, because one red never hides another:
a repository in the org and not in the roster, one in the roster and
not in the org, and the population's gaps. A repository whose
workflows cannot be read is CANNOT_JUDGE, never a gap (#692): unknown
is not clean, but it is the credential's failure, not the member's.
"""

import argparse
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from belt import (
    adoption_population,
    decoded,
    findings,
    identity,
    stele_findings,
    tracked,
)
from belt.skipped import skipped

TASK = "audit:adoption"
OPTOUT = "security/adoption-optout.txt"
# `stele derive population`'s statuses: 0 the roster and the listing
# agree; 1 they disagree, and the document is still printed, with no
# members and both directions named. Anything else (4, a population
# nobody could read; or the tool failing) is no population.
AGREED = 0
DISAGREED = 1


def workflows(owner: str, repo: str) -> set[str] | None:
    """List one repository's `.github/workflows`, asked of GitHub.

    Returns:
        The file names there, or None when GitHub would not say.

    """
    done = subprocess.run(
        [
            "gh",
            "api",
            f"repos/{owner}/{repo}/contents/.github/workflows",
            "--jq",
            ".[].name",
        ],
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        return None
    return set(done.stdout.splitlines())


def excused(rows: list[str], repo: str, artifact: str) -> bool:
    """Say whether a dated opt-out row excuses one artifact of one repository.

    A row is `repo artifact YYYY-MM-DD reason`.

    Returns:
        True when a row names both, with its date and a reason.

    """
    row = re.compile(
        rf"{re.escape(repo)}[ \t]+{re.escape(artifact)}"
        r"[ \t]+[0-9]{4}-[0-9]{2}-[0-9]{2}[ \t]+\S"
    )
    return any(row.match(line) for line in rows)


@dataclass
class Walk:
    """The walk's tallies: what was checked, what could not be, what is owed."""

    checked: int = 0
    blind: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    def judge(
        self,
        pop: adoption_population.Population,
        seen: dict[str, set[str]],
        canon: str,
        rows: list[str],
    ) -> None:
        """Judge every derived obligation of every member the walk could read."""
        for member in sorted(pop.members, key=adoption_population.by_repo):
            present = seen.get(member.repo)
            # A repo the walk could not read is already CANNOT_JUDGE;
            # judging it against an empty file list would manufacture
            # findings.
            if present is None:
                continue
            for artifact, names in adoption_population.obligations(member, canon):
                self.checked += 1
                if present & set(names) or excused(rows, member.repo, artifact):
                    continue
                self.gaps.append(
                    f"{member.repo}: missing {artifact} (no workflow named"
                    f" {'|'.join(names)}) and no opt-out row"
                )


def preconditions() -> str:
    """Check what the walk needs before it asks anybody anything.

    Returns:
        The org to walk.

    Raises:
        findings.RefusedError: what is missing. A git that cannot say
            what is tracked propagates.

    """
    if not tracked.has(stele_findings.POLICY):
        raise findings.RefusedError(
            f"{stele_findings.POLICY} missing — the roster IS the population,",
            [
                "so without it there is nothing to walk (#693); a canon-only audit",
                "reds on a missing input, never skips (#738)",
            ],
        )
    if shutil.which("gh") is None:
        raise findings.RefusedError("gh missing")
    if shutil.which("stele") is None:
        raise findings.RefusedError(
            f"{stele_findings.NO_STELE} — it holds the population"
        )
    if not os.environ.get("GH_TOKEN"):
        raise findings.RefusedError(
            "GH_TOKEN is unset — CANNOT_JUDGE. The population",
            [
                "contains a private member, and a credential that cannot see it",
                "enumerates a short org and reports the difference as adoption",
                "gaps (#692).",
            ],
        )
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER")
    if not owner:
        raise findings.RefusedError(
            "GITHUB_REPOSITORY_OWNER: audit:adoption walks an org the environment"
            " names (#579) — Actions sets it; a local run exports it",
        )
    return owner


def derive(owner: str) -> adoption_population.Population:
    """Ask stele for the population and read it.

    Returns:
        The population.

    Raises:
        findings.RefusedError: stele printed none.
        ExceptionGroup: the document was refused, then that no
            obligations were derived, two refusals in that order.

    """
    done = subprocess.run(
        [
            "stele",
            "derive",
            "population",
            "--policy",
            stele_findings.POLICY,
            "--org",
            owner,
        ],
        stdout=subprocess.PIPE,
    )
    if done.returncode not in {AGREED, DISAGREED}:
        raise findings.RefusedError(
            f"stele derive population exited {done.returncode} — CANNOT_JUDGE",
            ["(no population, no reconciliation: the roster would go unchecked)"],
        )
    try:
        return adoption_population.load(done.stdout)
    except findings.RefusedError as refused:
        raise ExceptionGroup(
            "the population document was refused",
            [
                refused,
                findings.RefusedError(
                    "the population document was refused, so no obligations"
                    " were derived"
                ),
            ],
        ) from None


def report(pop: adoption_population.Population, walk: Walk) -> int:
    """Name every red, each its own finding, or say the population is clean.

    Returns:
        0 when nothing is red, else 1.

    """
    red = 0
    if walk.blind:
        findings.finding(
            "",
            "CANNOT_JUDGE — could not read .github/workflows in:"
            f" {' '.join(walk.blind)}",
            [
                "The walk never saw these repositories, so it knows nothing about",
                "what they have adopted. Red because unknown is not clean (#266),",
                "but this is the credential's failure, not theirs: grant the token",
                "Contents: read on every member of the population (#692).",
            ],
        )
        red = 1
    if pop.undeclared:
        findings.finding(
            "",
            "in the org and NOT in the roster:",
            [
                *pop.undeclared,
                "The roster is the org's statement of its own shape, so a",
                "repository missing from it is walked by nothing and covered by",
                (
                    f"no claim. Declare it in {stele_findings.POLICY} — with its"
                    " tracks, or with an"
                ),
                "empty track list and a reason if it is an exclusion — or",
                "transfer it out (#266, #693).",
            ],
        )
        red = 1
    if pop.unlisted:
        findings.finding(
            "",
            "declared in the roster and NOT in the org listing:",
            [
                *pop.unlisted,
                "Either the repository is gone and the roster is stale, or the",
                "token cannot see it — both are red, and neither is clean.",
            ],
        )
        red = 1
    if walk.gaps:
        findings.finding(
            "",
            "population gaps:",
            [
                *walk.gaps,
                "wire the stub per docs/runbook.md, or record the exception in",
                f"{OPTOUT} as 'repo artifact YYYY-MM-DD reason' (#349 S7, #266).",
                "An artifact a repository's declared membership does not make",
                "applicable never reaches this list and needs no row (#693).",
            ],
        )
        red = 1
    if not red:
        print(
            f"{TASK}: {len(pop.members)} roster repo(s), {walk.checked} derived"
            " obligations, no silent gaps"
        )
    return red


def main(argv: list[str]) -> int:
    """Walk the population in the canon's checkout.

    Returns:
        0 when every member carries what it owes, else 1; 0 with the
        skip line outside the canon. A canon repository the identity
        cannot name is its refusal.

    """
    parser = argparse.ArgumentParser(
        prog="belt audit-adoption", description=__doc__.splitlines()[0]
    )
    parser.parse_args(argv)
    if not identity.is_canon():
        return skipped(f"no tracked {identity.DECLARATION}, not the canon")
    owner = preconditions()
    pop = derive(owner)
    canon = identity.field("repo")
    rows = (
        decoded.load_text(Path(OPTOUT).read_bytes()).splitlines()
        if tracked.has(OPTOUT)
        else []
    )
    walk = Walk()
    seen: dict[str, set[str]] = {}
    for member in pop.members:
        present = workflows(owner, member.repo)
        if present is None:
            walk.blind.append(member.repo)
        else:
            seen[member.repo] = present
    walk.judge(pop, seen, canon, rows)
    return report(pop, walk)
