"""Decide whether this repository releases itself to remedy an advisory.

`belt security-release` (#1167). Org canon: docs/release.md, "A fixed
main becomes a release".

The defect this answers: Renovate lands a security fix on main within
hours, and then nothing turns it into a release anyone can install.
Measured 2026-11-14: stele's and iiif-server's current releases
carried 26 and 11 undecided advisories, every fix already on main,
stele's Release PR green and unmerged for twelve weeks.

This command DECIDES and does nothing else. It merges nothing and holds
no write token: the workflow's second job performs the merge, with the
App token, only when this one says so. Every "no" is a sentence saying
which question failed, because a scheduled job that quietly does
nothing is indistinguishable from one that is broken.

The questions, in order; the first "no" ends the run:

1. Is a release pending, and is it one a machine may cut? A plan that
   releases nothing, or whose range asks for a breaking bump, is not.
   A break waits for a maintainer: it is the kind of release that
   needs a coordinated change somewhere else.
2. Is the Release PR the plan's own, unheld and mergeable? The `hold`
   label is the maintainer's veto.
3. Is the SUPPORTED release affected? Asked of what was published (the
   release's attested SBOMs, scanned and joined against the org's
   decisions by `stele assert blast-radius` in its single-repository
   form) and read from the fact stele states
   (`supportedReleasesAffected`), never re-derived here. No release is
   cut for an advisory on a release nobody is asked to install.
4. Would this release REMEDY any of it? At least one affected
   `package@version` must no longer resolve on the tree being
   released. Without this question the job is a loop: a finding main
   does not fix stays red after the release, and every later commit
   would cut another one.
5. Would the release survive its own publish? The same two belt tasks
   the publish path runs at the tag run here first, on the prepared
   tree. Failing here is free; failing after the tag burns a version
   number (stele v0.17.0, GO-2026-5932).

Questions 4 and 5 failing is the one case that needs a human (the
supported release is affected and main does not fix it), so it is said
in an issue, once, rather than in a log nobody opens.

INPUTS, from the environment: `PLAN` (the release plan `belt
prepare-release` wrote), `GITHUB_REPOSITORY`, `GH_TOKEN` (read access
to this repository; issues: write when `FILE_ISSUE` is true),
`FILE_ISSUE` ("true" to open the needs-a-human issue: the workflow sets
it, a local run leaves it unset) and `ORG_CANON_DIR` (the canon tree;
this package's own where unset). OUTPUTS, to `GITHUB_OUTPUT` when it is
set: `merge` (true only when all five questions pass), `pr` (the
Release PR number, when merge is true) and `reason` (one sentence: why,
or why not).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from belt import decoded, findings, tracked, typed_std
from belt.release import forge
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

ISSUE_TITLE = "the supported release carries an advisory and main does not remedy it"
# stele's exit statuses: PASS and FAIL are verdicts; CANNOT_JUDGE is a no.
VERDICTS = frozenset({0, 1})
CANNOT_JUDGE = 4
# What `go list -m` prints of a module: the replacement where there is one.
GO_MODULE = (
    "{{if .Replace}}{{.Replace.Path}}@{{.Replace.Version}}"
    "{{else}}{{.Path}}@{{.Version}}{{end}}"
)
# The lines of a failed publish check the issue quotes.
TAIL = 20
# "... (<ecosystem>)" closes a finding's detail.
ECOSYSTEM = re.compile(r"\(([^()]*)\)$")

ISSUE_BODY = """\
## Defect

`{supported}` is this repository's supported release and it ships an
advisory no decision covers. The scheduled security release declined to
cut a new one:

{why}

```text
{detail}
```

## Decided build

One of, per advisory: bump the dependency (or the toolchain) on `main`;
or record a decision in the canon's `security/vex/`. The scheduled job
releases by itself once `main` remedies at least one of them and passes
the publish path's own advisory checks.

## Done when

The canon's `slsa` leg `no published SBOM carries an undecided
advisory` no longer names
`{supported}`."""


class DeclinedError(Exception):
    """The decision is "do not release": declining is this job working."""

    def __init__(self, reason: str) -> None:
        """Keep the sentence that says which question failed."""
        super().__init__(reason)
        self.reason = reason


class FailedError(Exception):
    """The run cannot decide: a finding, and a red step."""

    def __init__(self, message: str) -> None:
        """Keep the finding's message."""
        super().__init__(message)
        self.message = message


def emit(*lines: str) -> None:
    """Append step outputs, where the run has a file for them."""
    outputs = os.environ.get("GITHUB_OUTPUT")
    if outputs:
        with Path(outputs).open("a", encoding="utf-8") as out:
            out.writelines(f"{line}\n" for line in lines)


def read_json(text: str, where: str) -> object:
    """Decode a document a tool printed or a file held.

    Returns:
        The value.

    Raises:
        FailedError: the document is refused, named by `where`.

    """
    try:
        return decoded.load_json(text)
    except decoded.UndecodableError as exc:
        msg = f"{where} is not readable: {exc}"
        raise FailedError(msg) from None


def releasable(plan: dict[str, object]) -> tuple[str, str]:
    """Question 1: a release a machine may cut.

    Returns:
        The release commit's subject and the Release PR's branch.

    Raises:
        DeclinedError: nothing to release, or a breaking release.

    """
    if plan.get("release") is not True:
        msg = "nothing to release: main carries no releasable change since the last tag"
        raise DeclinedError(msg)
    commit = decoded.as_object(plan.get("commit"), "the plan's commit")
    subject = decoded.as_str(commit.get("subject"), "the plan's commit subject")
    branch = decoded.as_object(plan.get("branch"), "the plan's branch")
    name = decoded.as_str(branch.get("name"), "the plan's branch name")
    bump = decoded.as_object(plan.get("bump") or {}, "the plan's bump")
    if bump.get("requested") == "major":
        msg = (
            "the pending release carries a breaking change,"
            " which waits for a maintainer"
        )
        raise DeclinedError(msg)
    return subject, name


def release_pr(repo: str, branch: str, subject: str) -> int:
    """Question 2: the plan's own Release PR, unheld and mergeable.

    Returns:
        The Release PR's number.

    Raises:
        FailedError: the pull requests could not be read. A failed read
            is never "no PR".
        DeclinedError: no open PR, a stale one, a held one or one that
            cannot merge as it stands.

    """
    done = forge.gh(
        "pr",
        "list",
        "--repo",
        repo,
        "--head",
        branch,
        "--state",
        "open",
        "--json",
        "number,title,labels,mergeStateStatus",
    )
    if done.returncode != 0:
        msg = "could not read this repository's pull requests"
        raise FailedError(msg)
    listed = decoded.as_array(read_json(done.stdout, "gh pr list"), "gh pr list")
    if not listed:
        msg = f"no open Release PR on {branch}"
        raise DeclinedError(msg)
    pr = decoded.as_object(listed[0], "the Release PR")
    number = decoded.as_int(pr.get("number"), "the Release PR's number")
    if pr.get("title") != subject:
        msg = (
            f"Release PR #{number} is not the release main now describes"
            f" ({subject}) — it has not been refreshed yet"
        )
        raise DeclinedError(msg)
    labels = decoded.as_array(pr.get("labels"), "the Release PR's labels")
    if any(decoded.as_object(x, "a label").get("name") == "hold" for x in labels):
        msg = f"Release PR #{number} carries the hold label"
        raise DeclinedError(msg)
    state = pr.get("mergeStateStatus")
    if state != "CLEAN":
        msg = f"Release PR #{number} is not mergeable as it stands ({state})"
        raise DeclinedError(msg)
    return number


def blast_radius(repo: str, canon: Path) -> dict[str, object]:
    """Ask stele whether the supported release, as published, is affected.

    The org canary lives in ONE repository's history, so the
    single-repository form cannot reproduce it and is asked without it.
    That is safe in this direction only: a scanner that cannot see
    reports nothing, nothing reported means no release, and the Monday
    audit, which does carry the canary, is the one that reds on a blind
    scanner.

    Returns:
        stele's report.

    Raises:
        DeclinedError: stele cannot judge the published SBOMs.
        FailedError: stele gave no verdict.

    """
    source = (canon / "slsa" / "assert-policy.json").read_text(encoding="utf-8")
    policy = decoded.as_object(read_json(source, "the assert policy"), "the policy")
    blast = policy.get("blastRadius")
    if decoded.is_object(blast):
        blast.pop("canary", None)
    with tempfile.TemporaryDirectory() as scratch:
        written = Path(scratch) / "assert-policy.json"
        written.write_text(json.dumps(policy), encoding="utf-8")
        sys.stdout.flush()
        done = subprocess.run(
            [
                typed_std.on_path("stele"),
                "assert",
                "blast-radius",
                "--repo",
                repo,
                "--policy",
                str(written),
                "--vex",
                str(canon / "security" / "vex"),
                "--json",
            ],
            stdout=subprocess.PIPE,
            text=True,
            check=False,
        )
    if done.returncode == CANNOT_JUDGE:
        msg = "the published SBOMs could not be judged (stele: CANNOT_JUDGE)"
        raise DeclinedError(msg)
    if done.returncode not in VERDICTS:
        msg = f"stele assert blast-radius exited {done.returncode}"
        raise FailedError(msg)
    return decoded.as_object(read_json(done.stdout, "stele's report"), "the report")


def fact(report: dict[str, object], name: str) -> str:
    """Read one fact stele states.

    Returns:
        Its value; empty when the report states none.

    """
    for listed in decoded.as_array(report.get("facts") or [], "the facts"):
        stated = decoded.as_object(listed, "a fact")
        if stated.get("name") == name:
            return decoded.as_str(stated.get("value"), f"the fact {name}")
    return ""


def of_this_repo(value: str, name: str) -> str:
    """Pick this repository's `repo@tag` out of a space-separated fact.

    Returns:
        The first `<name>@...` word; empty when there is none.

    """
    return next((w for w in value.split(" ") if w.startswith(f"{name}@")), "")


def affected(report: dict[str, object], name: str) -> str:
    """Question 3: the supported release, as published, is affected.

    Returns:
        The supported release, `<name>@<tag>`.

    Raises:
        DeclinedError: no supported release, or one carrying no
            undecided advisory.

    """
    supported = of_this_repo(fact(report, "supportedReleases"), name)
    if not supported:
        withheld = fact(report, "supersessionWithheld")
        why = withheld or "the policy declares no support window"
        msg = f"no supported release could be named for {name}: {why}"
        raise DeclinedError(msg)
    if not of_this_repo(fact(report, "supportedReleasesAffected"), name):
        msg = f"the supported release {supported} carries no undecided advisory"
        raise DeclinedError(msg)
    return supported


def go(*args: str) -> str:
    """Run one go command in the tree.

    Returns:
        What it printed.

    Raises:
        FailedError: it failed.

    """
    sys.stdout.flush()
    done = subprocess.run(
        [typed_std.on_path("go"), *args], stdout=subprocess.PIPE, text=True, check=False
    )
    if done.returncode != 0:
        msg = f"go {args[0]} exited {done.returncode}"
        raise FailedError(msg)
    return done.stdout


def resolved_go() -> list[str]:
    """Name what the Go module resolves, and the toolchain's stdlib.

    A module with no toolchain to resolve it is a loud failure, never a
    skip: skipped, every Go finding would compare against nothing and
    the answer would be "main remedies nothing" about a tree nobody
    looked at (found by running this against stele's main). Module
    paths are lowercased: the finding's package is in purl-canonical
    form, which for golang is lowercase (stele docs/vex-join.md).

    Returns:
        `Go <path>@<version>` lines.

    Raises:
        FailedError: no go to resolve it with.

    """
    if shutil.which("go") is None:
        msg = "go.mod present but go missing — pin go in mise.toml"
        raise FailedError(msg)
    modules = go("list", "-m", "-f", GO_MODULE, "all").splitlines()
    toolchain = go("env", "GOVERSION").strip().removeprefix("go")
    return [f"Go {m.lower()}" for m in modules] + [f"Go stdlib@v{toolchain}"]


def resolved_crates() -> list[str]:
    """Name every package Cargo.lock resolves.

    Returns:
        `crates.io <name>@<version>` lines.

    Raises:
        FailedError: the lockfile is not TOML.

    """
    text = Path("Cargo.lock").read_text(encoding="utf-8")
    try:
        lock = decoded.load_toml(text)
    except decoded.UndecodableError as exc:
        msg = f"Cargo.lock is not readable: {exc}"
        raise FailedError(msg) from None
    out = []
    for listed in decoded.as_array(lock.get("package") or [], "Cargo.lock's packages"):
        package = decoded.as_object(listed, "a Cargo.lock package")
        name = decoded.as_str(package.get("name"), "a package's name")
        version = decoded.as_str(package.get("version"), f"{name}'s version")
        out.append(f"crates.io {name}@{version}")
    return out


def resolved_npm() -> list[str]:
    """Name every package package-lock.json resolves.

    Returns:
        `npm <name>@<version>` lines, the name less its install path.

    """
    text = Path("package-lock.json").read_text(encoding="utf-8")
    lock = decoded.as_object(read_json(text, "package-lock.json"), "package-lock.json")
    packages = decoded.as_object(lock.get("packages") or {}, "its packages")
    out = []
    for key, value in packages.items():
        version = decoded.as_object(value, key).get("version")
        if key and version is not None:
            name = key.rsplit("node_modules/", 1)[-1]
            out.append(f"npm {name}@{decoded.as_str(version, key)}")
    return out


def resolved() -> set[str]:
    """Name what the tree being released resolves, by ecosystem.

    Returns:
        `<ecosystem> <package>@<version>` lines.

    """
    lines: list[str] = []
    if tracked.has("go.mod"):
        lines += resolved_go()
    if tracked.has("Cargo.lock"):
        lines += resolved_crates()
    if tracked.has("package-lock.json"):
        lines += resolved_npm()
    return set(lines)


def supported_findings(
    report: dict[str, object], supported: str
) -> list[tuple[str, str]]:
    """Read the supported release's findings.

    Returns:
        Each finding's assertion and detail, sorted, each once.

    """
    out = set()
    for listed in decoded.as_array(report.get("findings") or [], "the findings"):
        found = decoded.as_object(listed, "a finding")
        if found.get("subject") == supported:
            out.add((
                decoded.as_str(found.get("assertion"), "a finding's assertion"),
                decoded.as_str(found.get("detail"), "a finding's detail"),
            ))
    return sorted(out)


def compare(
    found: list[tuple[str, str]], resolves: set[str]
) -> tuple[list[str], list[str]]:
    """Hold each finding against what the tree resolves.

    A finding is `<advisory>:<package>@<version>`, its detail closing
    `(<ecosystem>)`. One in an ecosystem nothing here resolves (an OS
    layer, say) is neither proof of a remedy nor a reason to refuse one.

    Returns:
        The findings the tree remedies, and those it still resolves.

    """
    remedied: list[str] = []
    standing: list[str] = []
    for assertion, detail in found:
        if not assertion:
            continue
        package = assertion.split(":", 1)[-1]
        match = ECOSYSTEM.search(detail)
        closing = typed_std.group(match, 1) if match else None
        ecosystem = (closing if closing is not None else detail).split(":", 1)[0]
        if not any(line.startswith(f"{ecosystem} ") for line in resolves):
            continue
        if f"{ecosystem} {package}" in resolves:
            standing.append(assertion)
        else:
            remedied.append(assertion)
    return remedied, standing


def needs_human(repo: str, supported: str, why: str, detail: str) -> NoReturn:
    """Decline in a way only a person can turn into a yes.

    When asked to (`FILE_ISSUE`), the issue is filed once: an open one
    already says it.

    Raises:
        DeclinedError: always, with `why`.
        FailedError: the issues could not be read or the issue not
            opened. A failed read is never read as "no issue yet":
            that files a duplicate on every run for as long as the
            forge is degraded.

    """
    if os.environ.get("FILE_ISSUE") == "true":
        done = forge.gh(
            "issue",
            "list",
            "--repo",
            repo,
            "--state",
            "open",
            "--search",
            f'in:title "{ISSUE_TITLE}"',
            "--json",
            "number",
        )
        if done.returncode != 0:
            msg = "could not read this repository's issues"
            raise FailedError(msg)
        listed = decoded.as_array(read_json(done.stdout, "gh issue list"), "issues")
        if not listed:
            body = ISSUE_BODY.format(supported=supported, why=why, detail=detail)
            created = forge.gh(
                "issue",
                "create",
                "--repo",
                repo,
                "--title",
                ISSUE_TITLE,
                "--body",
                body,
            )
            if created.returncode != 0:
                msg = "could not open the needs-a-maintainer issue"
                raise FailedError(msg)
            print("security-release: opened an issue — this one needs a maintainer")
    raise DeclinedError(why)


def publish_checks() -> Iterator[tuple[str, subprocess.CompletedProcess[str]]]:
    """Run the publish path's own advisory checks, in order, on this tree.

    Yields:
        Each task and how it finished; the caller stops at the first red.

    """
    sys.stdout.flush()
    yield (
        "audit:deny",
        subprocess.run(
            [typed_std.on_path("mise"), "run", "audit:deny"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        ),
    )
    yield (
        "audit:go-vulns",
        subprocess.run(
            [typed_std.on_path("mise"), "run", "audit:go-vulns"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        ),
    )


def decide(plan_path: Path, repo: str, canon: Path) -> tuple[int, str]:
    """Ask the five questions; the first "no" raises DeclinedError.

    Returns:
        The Release PR's number and the reason to merge it.

    """
    name = repo.split("/", 1)[-1]
    plan_text = plan_path.read_text(encoding="utf-8")
    plan = decoded.as_object(read_json(plan_text, "the release plan"), "the plan")
    subject, branch = releasable(plan)
    number = release_pr(repo, branch, subject)
    report = blast_radius(repo, canon)
    supported = affected(report, name)
    remedied, standing = compare(supported_findings(report, supported), resolved())
    # Nothing comparable is not "nothing remedied". An image whose only
    # findings are in its OS layer is remedied by the rebuild a release
    # IS, and this tree cannot say whether the base has moved, so the
    # release is not refused on it and the publish checks decide.
    if standing and not remedied:
        why = (
            f"main still resolves every affected package of {supported} at its"
            " affected version, so a release would remedy nothing"
        )
        needs_human(repo, supported, why, "\n".join(standing))
    if remedied:
        print("security-release: releasing would remedy:")
        print("\n".join(f"  {each}" for each in remedied))
    else:
        print(
            f"security-release: no finding of {supported} is in an ecosystem"
            " this tree resolves — a rebuild is the remedy"
        )
    for task, done in publish_checks():
        if done.returncode != 0:
            why = (
                f"main would refuse its own publish: {task} fails on the tree"
                " being released"
            )
            last = "\n".join(done.stdout.rstrip("\n").split("\n")[-TAIL:])
            needs_human(repo, supported, why, last)
    print(f"security-release: yes — merge Release PR #{number} ({subject})")
    return number, f"{supported} is affected and main remedies it"


def main(argv: list[str]) -> int:
    """Decide whether this repository releases itself.

    Returns:
        0 on a decision, yes or no; 1 when none could be made.

    """
    argparse.ArgumentParser(
        prog="belt security-release",
        description="Decide whether to release to remedy an advisory",
    ).parse_args(argv)
    for name, unset in (
        ("PLAN", "PLAN is unset — belt prepare-release writes it"),
        ("GITHUB_REPOSITORY", "GITHUB_REPOSITORY is unset"),
    ):
        if not os.environ.get(name):
            findings.finding("", unset)
            return 1
    for tool in ("gh", "stele"):
        if shutil.which(tool) is None:
            findings.finding("", f"{tool} missing from the belt")
            return 1
    canon = Path(os.environ.get("ORG_CANON_DIR") or ROOT)
    try:
        number, reason = decide(
            Path(os.environ["PLAN"]), os.environ["GITHUB_REPOSITORY"], canon
        )
    except DeclinedError as no:
        print(f"security-release: no — {no.reason}")
        emit("merge=false", f"reason={no.reason}")
        return 0
    except FailedError as failed:
        findings.finding("", failed.message)
        return 1
    except decoded.UndecodableError as shape:
        findings.finding("", f"cannot decide: {shape}")
        return 1
    emit("merge=true", f"pr={number}", f"reason={reason}")
    return 0
