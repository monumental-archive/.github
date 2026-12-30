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
in an issue, once, rather than in a log nobody opens: labelled
`red-check`, opened by the belt's one way to open an issue
(belt/standing_issue.py, #3563). A run that would release, or finds the
supported release unaffected, closes it. A "no" to question 1 or 2 comes
before question 3, so where the issue is open the run asks question 3
for it alone, and the "no" stands. A scan that cannot judge closes
nothing.

INPUTS, from the environment: `PLAN` (the release plan `belt
prepare-release` wrote, blank where it found nothing to release),
`GITHUB_REPOSITORY`, `GH_TOKEN` (read access
to this repository; issues: write when `FILE_ISSUE` is true),
`FILE_ISSUE` ("true" to open and close the needs-a-human issue: the
workflow sets it, a local run leaves it unset), and, where an issue is
closed, `GITHUB_SERVER_URL` and `GITHUB_RUN_ID`, which name the run. The
canon tree whose policy and VEX decisions are read is this package's own
(belt/tree.py). OUTPUTS, to `GITHUB_OUTPUT` when it is set: `merge` (true
only when all five questions pass), `pr` (the Release PR number, when
merge is true) and `reason` (one sentence: why, or why not).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, NoReturn

from belt import (
    decoded,
    findings,
    inputs,
    pinned,
    standing_issue,
    stele_findings,
    tracked,
    typed_std,
    workflow_command,
)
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

{detail}

## Decided build

One of, per advisory: bump the dependency (or the toolchain) on `main`;
or record a decision in the canon's `security/vex/`. The scheduled job
releases by itself once `main` remedies at least one of them and passes
the publish path's own advisory checks.

## Done when

The canon's `slsa` leg `no published SBOM carries an undecided
advisory` no longer names
`{supported}`."""


class Package(NamedTuple):
    """A package the tree being released resolves."""

    # In the words a finding's detail closes with: `Go`, `crates.io`.
    ecosystem: str
    # `<name>@<version>`, as a finding's assertion names it.
    package: str


type Resolved = set[Package]


NOTHING_TO_RELEASE = (
    "nothing to release: main carries no releasable change since the last tag"
)


class DeclinedError(Exception):
    """The decision is "do not release", in the sentence that says why."""


def emit(outputs: dict[str, str]) -> None:
    """State the decision, where the run has a file for a step's outputs."""
    file = os.environ.get("GITHUB_OUTPUT")
    if file:
        workflow_command.assign(Path(file), outputs)


def read_json(source: bytes, where: str) -> object:
    """Decode a document a tool printed.

    Returns:
        The value.

    Raises:
        findings.RefusedError: the document is refused, named by `where`.

    """
    try:
        return decoded.load_json(source)
    except decoded.UndecodableError as exc:
        raise findings.RefusedError(f"{where} is not readable: {exc}") from None


def releasable(plan: dict[str, object]) -> tuple[str, str]:
    """Question 1: a release a machine may cut.

    Returns:
        The release commit's subject and the Release PR's branch.

    Raises:
        DeclinedError: nothing to release, or a breaking release.

    """
    if plan.get("release") is not True:
        raise DeclinedError(NOTHING_TO_RELEASE)
    commit = decoded.as_object(plan.get("commit"), "the plan's commit")
    subject = decoded.as_str(commit.get("subject"), "the plan's commit subject")
    branch = decoded.as_object(plan.get("branch"), "the plan's branch")
    name = decoded.as_str(branch.get("name"), "the plan's branch name")
    bump = decoded.as_object(plan.get("bump") or {}, "the plan's bump")
    if bump.get("requested") == "major":
        raise DeclinedError(
            "the pending release carries a breaking change,"
            " which waits for a maintainer"
        )
    return subject, name


def release_pr(repo: str, branch: str, subject: str) -> int:
    """Question 2: the plan's own Release PR, unheld and mergeable.

    Returns:
        The Release PR's number.

    Raises:
        findings.RefusedError: the pull requests could not be read. A failed read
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
        raise findings.RefusedError("could not read this repository's pull requests")
    listed = decoded.as_array(read_json(done.stdout, "gh pr list"), "gh pr list")
    if not listed:
        raise DeclinedError(f"no open Release PR on {branch}")
    pr = decoded.as_object(listed[0], "the Release PR")
    number = decoded.as_int(pr.get("number"), "the Release PR's number")
    if pr.get("title") != subject:
        raise DeclinedError(
            f"Release PR #{number} is not the release main now describes"
            f" ({subject}) — it has not been refreshed yet"
        )
    labels = decoded.as_array(pr.get("labels"), "the Release PR's labels")
    if any(decoded.as_object(x, "a label").get("name") == "hold" for x in labels):
        raise DeclinedError(f"Release PR #{number} carries the hold label")
    state = pr.get("mergeStateStatus")
    if state != "CLEAN":
        raise DeclinedError(
            f"Release PR #{number} is not mergeable as it stands ({state})"
        )
    return number


def blast_radius(repo: str) -> dict[str, object]:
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
        findings.RefusedError: stele gave no verdict.

    """
    canonical = ROOT / stele_findings.POLICY
    policy = decoded.as_object(decoded.json_file(canonical), "the policy")
    blast = policy.get("blastRadius")
    if decoded.is_object(blast):
        blast.pop("canary", None)
    with tempfile.TemporaryDirectory() as scratch:
        written = Path(scratch) / canonical.name
        written.write_text(json.dumps(policy))
        done = subprocess.run(
            [
                pinned.tool("stele"),
                "assert",
                "blast-radius",
                "--repo",
                repo,
                "--policy",
                str(written),
                "--vex",
                str(ROOT / "security" / "vex"),
                "--json",
            ],
            stdout=subprocess.PIPE,
        )
    if done.returncode == CANNOT_JUDGE:
        raise DeclinedError(
            "the published SBOMs could not be judged (stele: CANNOT_JUDGE)"
        )
    if done.returncode not in VERDICTS:
        raise findings.RefusedError(
            f"stele assert blast-radius exited {done.returncode}"
        )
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


def of_this_repo(value: str, name: str) -> str | None:
    """Pick this repository's `repo@tag` out of a space-separated fact.

    Returns:
        The first `<name>@...` word; None when there is none.

    """
    return next((w for w in value.split() if w.startswith(f"{name}@")), None)


def supported_release(report: dict[str, object], name: str) -> str:
    """Name the release question 3 is asked of.

    Returns:
        The supported release, `<name>@<tag>`.

    Raises:
        DeclinedError: no supported release.

    """
    supported = of_this_repo(fact(report, "supportedReleases"), name)
    if supported is None:
        withheld = fact(report, "supersessionWithheld")
        why = withheld or "the policy declares no support window"
        raise DeclinedError(f"no supported release could be named for {name}: {why}")
    return supported


def is_affected(report: dict[str, object], name: str) -> bool:
    """Question 3: the supported release, as published, is affected.

    Returns:
        True when it carries an undecided advisory.

    """
    return of_this_repo(fact(report, "supportedReleasesAffected"), name) is not None


def go(*args: str) -> str:
    """Run one go command in the tree.

    Returns:
        What it printed.

    Raises:
        findings.RefusedError: it failed, or printed what is not text.

    """
    done = subprocess.run([pinned.toolchain("go"), *args], stdout=subprocess.PIPE)
    if done.returncode != 0:
        raise findings.RefusedError(f"go {args[0]} exited {done.returncode}")
    try:
        return decoded.load_text(done.stdout)
    except decoded.UndecodableError as exc:
        raise findings.RefusedError(f"go {args[0]} is not readable: {exc}") from None


def resolved_go() -> Resolved:
    """Name what the Go module resolves, and the toolchain's stdlib.

    A module with no toolchain to resolve it is a loud failure, never a
    skip: skipped, every Go finding would compare against nothing and
    the answer would be "main remedies nothing" about a tree nobody
    looked at (found by running this against stele's main). Module
    paths are lowercased: the finding's package is in purl-canonical
    form, which for golang is lowercase (stele docs/vex-join.md).

    Returns:
        Each module, and the stdlib at the toolchain's version.

    """
    modules = decoded.lines(go("list", "-m", "-f", GO_MODULE, "all"))
    toolchain = go("env", "GOVERSION").strip().removeprefix("go")
    stdlib = Package("Go", f"stdlib@v{toolchain}")
    return {Package("Go", m.lower()) for m in modules} | {stdlib}


def resolved_crates() -> Resolved:
    """Name every package Cargo.lock resolves.

    Returns:
        Each package of the lockfile.

    """
    lock = decoded.toml_file(Path("Cargo.lock"))
    out = set()
    for listed in decoded.as_array(lock.get("package") or [], "Cargo.lock's packages"):
        package = decoded.as_object(listed, "a Cargo.lock package")
        name = decoded.as_str(package.get("name"), "a package's name")
        version = decoded.as_str(package.get("version"), f"{name}'s version")
        out.add(Package("crates.io", f"{name}@{version}"))
    return out


def resolved() -> Resolved:
    """Name what the tree being released resolves, in every ecosystem it has.

    Returns:
        Each package, with its ecosystem.

    """
    readers = (
        ("go.mod", resolved_go),
        ("Cargo.lock", resolved_crates),
    )
    return {each for marker, read in readers if tracked.has(marker) for each in read()}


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
    found: list[tuple[str, str]], resolves: Resolved
) -> tuple[list[str], list[str]]:
    """Hold each finding against what the tree resolves.

    A finding is `<advisory>:<package>@<version>`, its detail closing
    `(<ecosystem>)`. One in an ecosystem nothing here resolves (an OS
    layer, say) is neither proof of a remedy nor a reason to refuse one.

    Returns:
        The findings the tree remedies, and those it still resolves.

    Raises:
        decoded.UndecodableError: an assertion has no colon or a second,
            or no version.

    """
    ecosystems = {each.ecosystem for each in resolves}
    remedied: list[str] = []
    standing: list[str] = []
    for assertion, detail in found:
        match = ECOSYSTEM.search(detail)
        if not assertion or match is None:
            continue
        ecosystem = typed_std.required(match, 1)
        if ecosystem not in ecosystems:
            continue
        _, colon, package = assertion.partition(":")
        if not colon or ":" in package or "@" not in package:
            raise decoded.UndecodableError(
                f"a finding's assertion is not <advisory>:<package>@<version>:"
                f" {assertion}"
            )
        if Package(ecosystem, package) in resolves:
            standing.append(assertion)
        else:
            remedied.append(assertion)
    return remedied, standing


def keeps_issue() -> bool:
    """Say whether this run opens and closes the needs-a-human issue.

    Returns:
        True when `FILE_ISSUE` asks for it.

    """
    return os.environ.get("FILE_ISSUE") == "true"


def needs_human(repo: str, supported: str, why: str, detail: str) -> NoReturn:
    """Decline in a way only a person can turn into a yes.

    When asked to (`FILE_ISSUE`), the issue is filed once: an open one
    already says it. Issues that cannot be read, or an issue that cannot
    be opened, end the run as standing_issue's refusal, never as "no
    issue yet".

    Raises:
        DeclinedError: always, with `why`.

    """
    if keeps_issue():
        quoted = standing_issue.fenced(detail)
        body = ISSUE_BODY.format(supported=supported, why=why, detail=quoted)
        labels = (standing_issue.LABEL,)
        if standing_issue.file_issue(repo, ISSUE_TITLE, body, labels) is None:
            workflow_command.say(
                "security-release: opened an issue — this one needs a maintainer"
            )
    raise DeclinedError(why)


def open_issues(repo: str) -> list[standing_issue.Issue]:
    """List the open issues `needs_human` filed.

    Returns:
        Every open issue of its title; none, and nothing is asked, in a
        run that keeps no issue.

    """
    if not keeps_issue():
        return []
    return [i for i in standing_issue.every_open(repo) if i.title == ISSUE_TITLE]


def close(repo: str, issues: list[standing_issue.Issue], why: str) -> None:
    """Close issues that no longer hold, saying `why` and naming the run."""
    for issue in issues:
        server = inputs.required("GITHUB_SERVER_URL")
        run_id = inputs.required("GITHUB_RUN_ID")
        run_url = f"{server}/{repo}/actions/runs/{run_id}"
        said = f"No longer needed: {why}, by {run_url}."
        standing_issue.close(repo, issue.number, said)
        workflow_command.say(
            f"security-release: closed #{issue.number} — nobody is needed"
        )


def unaffected(supported: str) -> str:
    """Word question 3's "no".

    Returns:
        The sentence, for the decision and the issue it closes.

    """
    return f"the supported release {supported} carries no undecided advisory"


def ask_for_the_issue(repo: str, name: str) -> None:
    """Ask question 3 for an open issue, in a run that stopped before it.

    With none open nothing is scanned. The issue is closed where the
    supported release is not affected, and stands where it is or where
    that cannot be judged.
    """
    issues = open_issues(repo)
    if not issues:
        return
    try:
        report = blast_radius(repo)
        supported = supported_release(report, name)
    except DeclinedError as unknown:
        workflow_command.say(f"security-release: the open issue stands — {unknown}")
        return
    if not is_affected(report, name):
        close(repo, issues, unaffected(supported))


def publish_checks() -> Iterator[tuple[str, subprocess.CompletedProcess[bytes]]]:
    """Run the publish path's own advisory checks, in order, on this tree.

    Each task is named in its own call: the install laws read the tasks a
    helper runs from its subprocess calls' arguments (belt/python_runs.py).

    Yields:
        Each task and how it finished; the caller stops at the first red.

    """
    yield (
        "audit:deny",
        subprocess.run(
            ["mise", "run", "audit:deny"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ),
    )
    yield (
        "audit:go-vulns",
        subprocess.run(
            ["mise", "run", "audit:go-vulns"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ),
    )


def candidate(plan_path: str, repo: str) -> tuple[int, str]:
    """Questions 1 and 2: the release that could be cut, if there is one.

    Returns:
        The Release PR's number and subject.

    Raises:
        DeclinedError: the first "no".

    """
    if not plan_path:
        raise DeclinedError(NOTHING_TO_RELEASE)
    plan = decoded.as_object(decoded.json_file(Path(plan_path)), "the plan")
    subject, branch = releasable(plan)
    return release_pr(repo, branch, subject), subject


def decide(plan_path: str, repo: str) -> tuple[int, str]:
    """Ask the five questions, in order.

    A `repo` that is not `owner/name` is the reader's refusal.

    Returns:
        The Release PR's number and the reason to merge it.

    Raises:
        DeclinedError: the first "no".

    """
    name = inputs.repository(repo).name
    try:
        number, subject = candidate(plan_path, repo)
    except DeclinedError:
        ask_for_the_issue(repo, name)
        raise
    report = blast_radius(repo)
    supported = supported_release(report, name)
    if not is_affected(report, name):
        why = unaffected(supported)
        close(repo, open_issues(repo), why)
        raise DeclinedError(why)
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
        workflow_command.say("security-release: releasing would remedy:")
        for each in remedied:
            workflow_command.say(f"  {each}")
    else:
        workflow_command.say(
            f"security-release: no finding of {supported} is in an ecosystem"
            " this tree resolves — a rebuild is the remedy"
        )
    for task, done in publish_checks():
        if done.returncode != 0:
            why = (
                f"main would refuse its own publish: {task} fails on the tree"
                " being released"
            )
            log = decoded.shown_text(done.stdout)
            last = "\n".join(decoded.lines(log)[-TAIL:])
            needs_human(repo, supported, why, last)
    reason = f"{supported} is affected and main remedies it"
    close(repo, open_issues(repo), reason)
    workflow_command.say(
        f"security-release: yes — merge Release PR #{number} ({subject})"
    )
    return number, reason


def main(argv: list[str]) -> int:
    """Decide whether this repository releases itself.

    Returns:
        0 on a decision, yes or no.

    Raises:
        findings.RefusedError: no decision could be made; the launcher
            writes it and ends 1.

    """
    argparse.ArgumentParser(
        prog="belt security-release",
        description="Decide whether to release to remedy an advisory",
    ).parse_args(argv)
    plan = inputs.stated("PLAN", "belt prepare-release writes it")
    repo = inputs.required("GITHUB_REPOSITORY")
    pinned.tool("gh")
    pinned.tool("stele")
    try:
        number, reason = decide(plan, repo)
    except DeclinedError as no:
        workflow_command.say(f"security-release: no — {no}")
        emit({"merge": "false", "reason": f"{no}"})
        return 0
    except decoded.UndecodableError as shape:
        raise findings.RefusedError(
            f"cannot decide: {shape}", subject=shape.subject
        ) from shape
    emit({"merge": "true", "pr": f"{number}", "reason": reason})
    return 0
