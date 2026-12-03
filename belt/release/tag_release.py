"""Tag the merged Release PR and cut its draft release (release phase 1).

`belt tag-release` is release phase 1, step 2: the Release PR has been
merged, so it tags it and cuts the draft release. It publishes nothing:
pushing the tag is what starts phase 2 (the repository's publish
workflow), which builds, proves, signs and fills the draft. Org canon;
docs/release.md says where it sits.

THE PLAN'S. The tag and the notes are the plan's (stele#155), derived
here from the merged release commit rather than re-detected. What stays
is capability and the one check the plan cannot make, the pgrx upgrade
path (below).

THE APP TOKEN. The tag MUST be pushed with the tag-mint App token. Tags
pushed with the default GITHUB_TOKEN do not trigger workflows (GitHub's
recursion guard), and a release that silently triggers nothing looks
exactly like a success. The App is also the sole bypass actor on the
org's v* creation ruleset: this job is the only place in the org a
release tag can come from. The step sets the remote and `GH_TOKEN`;
this command reads `GITHUB_REPOSITORY`.

A RESUME IS ASKED OF HEAD, before the plan (#864). A re-dispatch onto a
commit that already carries its release tag has nothing left to do: the
tag is minted and the version spent. That is not a failure, and a
release path that reds when it should no-op is what trains people to
re-run past red. The plan cannot answer it: once the tag is on HEAD the
commit range is empty, so `stele derive release-plan` correctly reports
`release=false` and names no tag at all. The highest tag wins if a
commit somehow carries several, so the anomaly is reported
deterministically.

A REFUSED PLAN is reported as one (#864): the job went red carrying
stele's message and nothing of this step's, so a refused plan could not
be told from a crashed binary. Each refusal the plan names is one
annotated finding (#1660).

ONLY A RELEASE COMMIT IS TAGGED. A workflow_dispatch on an ordinary
commit would otherwise mint a tag for a version whose manifests and
changelog were never prepared. The subject compared against is the
plan's own rendering, so the guard and the commit that satisfies it come
from one template.

THE PGRX UPGRADE PATH (seam 5 of #358). The path is derived on the
Release PR against the release published at derivation time, and the PR
machinery runs before the previous release's publish has finished, so a
PR derived inside that window starts its path from a version about to
be superseded, and the publish guard (build-pgrx-extension.yml) would
find it only after this tag exists, burning an immutable version number
(release-lab v0.24.3). This is the same check at the last reversible
moment: a stale derivation refuses the MINT, and nothing burns. The
predecessor is belt/release/pgrx/previous_release.py's (#1592). It is
here rather than in the plan because it compares a derived file against
what a DIFFERENT release published, which the plan has no reach into.
No control files, or no installable predecessor, pass.

SIGNED, NOT MERELY ANNOTATED (#349 S4): gitsign puts a keyless x509
signature in the tag object, under the same Sigstore root of trust as
every other org signature, so an App-minted tag and a hand-minted
break-glass tag are told apart by inspection. Fail closed: a tag the
signer cannot sign is not minted. In Actions gitsign takes the ambient
OIDC token, the workflow's identity. `rekorMode=offline` is a
mint-semantics decision (stele#167, stele#173): only `offline` embeds
the transparency-log entry in the signature, so the tag verifies
against a countersigned instant with no network at read time. The two
modes log different subjects in Rekor, so this changed what the org's
tags are recorded as, from the first tag minted so. Resolving the entry
online at read time was rejected (stele#173): it makes the verdict
depend on a search index the signer does not control.

ONE PUSH REFUSAL IS NAMED (#1322). GitHub judges an App creating a ref
by comparing that ref's workflow files with the default branch's tip,
and the tag-mint App holds no `workflows` permission, by decision
(#165). A workflow-changing commit merged after the release commit
makes the push refusable until the default branch's workflow files
equal the release commit's again (edtf v1.3.5: refused twice). A
refused push mints nothing and spends nothing, so the local tag is
dropped with it. Any other push failure keeps git's own output and
status.

THE DRAFT. The notes are the plan's changelog section, the text
reviewers approved in the Release PR. Draft, always: immutability
applies when a release is published, so a release made public now could
never receive phase 2's assets, and a phase 2 that dies leaves nothing
public.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from belt import decoded, findings, typed_std
from belt.release.pgrx import previous_release

GROUPS = (
    "feat=Added,fix=Fixed,perf=Performance,refactor=Changed"
    ",docs=Documentation,test=Testing,build=Build,ci=CI"
    ",chore(deps)=Dependencies,revert=Reverted"
)
ORDER = (
    "Breaking,Added,Changed,Fixed,Performance,Documentation"
    ",Testing,Build,CI,Dependencies,Reverted"
)
WORKFLOW_REFUSAL = "refusing to allow a GitHub App to create or update workflow"


class StoppedError(RuntimeError):
    """The mint stopped; its status is the step's, and why has been said."""

    def __init__(self, status: int) -> None:
        """Keep the status the step exits with."""
        super().__init__(status)
        self.status = status


def git(*args: str) -> str:
    """Run one git read the step cannot do without.

    Returns:
        Its output, trailing newlines dropped.

    Raises:
        StoppedError: git failed; it said why.

    """
    sys.stdout.flush()
    done = subprocess.run(
        [typed_std.on_path("git"), *args],
        stdout=subprocess.PIPE,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise StoppedError(done.returncode)
    return done.stdout.rstrip("\n")


def version_key(tag: str) -> tuple[int, ...]:
    """Order release tags as `sort -V` does for `v<major>.<minor>.<patch>`.

    Returns:
        The tag's numbers, in order.

    """
    digits = "".join(c if c.isdigit() else " " for c in tag)
    return tuple(int(n) for n in digits.split())


def resumed() -> str:
    """Name the release tag HEAD already carries, the highest if several.

    Returns:
        The tag, or empty when HEAD carries none.

    """
    tags = git("tag", "--points-at", "HEAD", "--list", "v[0-9]*").split()
    return max(tags, key=version_key) if tags else ""


def derive(plan: Path, repo: str) -> dict[str, object]:
    """Derive the release plan from the local history.

    Returns:
        The plan document.

    Raises:
        StoppedError: stele refused the plan; its refusal is printed
            above, and no plan file is written when it refuses.

    """
    url = f"https://github.com/{repo}"
    sys.stdout.flush()
    done = subprocess.run(
        [
            typed_std.on_path("stele"),
            "derive",
            "release-plan",
            "--git-dir",
            ".",
            "--groups",
            GROUPS,
            "--group-order",
            ORDER,
            "--breaking-group",
            "Breaking",
            "--compare-url",
            f"{url}/compare/",
            "--release-url",
            f"{url}/releases/tag/",
            "--pull-url",
            f"{url}/pull/",
            "--out",
            str(plan),
        ],
        check=False,
    )
    if done.returncode != 0:
        findings.finding(
            "",
            "the release plan was refused — see the refusal above",
            [
                "Nothing was minted and no version was spent. A 'tag-taken'",
                "refusal means the namespace already carries this version:",
                "the release is done, or the tag was minted outside this job.",
            ],
        )
        raise StoppedError(1)
    text = plan.read_text(encoding="utf-8")
    return decoded.as_object(decoded.load_json(text), "the release plan")


def field(document: dict[str, object], *path: str) -> str:
    """Read a string of the plan, as `jq -r '.a.b // ""'` would.

    Returns:
        The string; empty where the field is absent or not a string.

    """
    value: object = document
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    return value if isinstance(value, str) else ""


def refusals(plan: dict[str, object]) -> list[str]:
    """Read each refusal the plan names as `<cause>: <detail>`.

    Returns:
        The refusals, in the plan's order.

    """
    listed = decoded.as_array(plan.get("refusals") or [], "the plan's refusals")
    out = []
    for each in listed:
        refusal = decoded.as_object(each, "a refusal")
        out.append(f"{field(refusal, 'cause')}: {field(refusal, 'detail')}")
    return out


def refuse(message: str, plan: dict[str, object]) -> None:
    """Say why nothing is minted, then each refusal the plan names.

    Raises:
        StoppedError: always, with status 1.

    """
    findings.finding("", message)
    for refusal in refusals(plan):
        findings.finding("", refusal, annotate=True)
    raise StoppedError(1)


def check_upgrade_paths(repo: str, tag: str, version: str) -> None:
    """Refuse the mint where a pgrx extension has no path from its predecessor.

    Raises:
        StoppedError: the listing could not be read, or a path is missing.

    """
    controls = git("ls-files", "*.control").splitlines()
    if not controls:
        return
    status, rows = previous_release.listing(repo)
    if status != 0:
        _, name = previous_release.control_parts(controls[0])
        findings.finding(
            "",
            f"refusing to mint {tag} — the release listing could not be read",
            [f"to find {name}'s predecessor; nothing was minted, re-run this job."],
        )
        raise StoppedError(1)
    for control in controls:
        sql_dir, name = previous_release.control_parts(control)
        graph = previous_release.upgrade_graph(sql_dir, name)
        prev = previous_release.predecessor(rows, graph, name, version)
        if prev is None:
            continue
        upgrade = f"{Path(control).parent}/sql/{name}--{prev.version}--{version}.sql"
        if not Path(upgrade).is_file():
            findings.finding(
                "",
                f"refusing to mint {tag} — no upgrade path {upgrade}"
                f" from published {prev.version} ({prev.tag})",
                [
                    (
                        f"The Release PR derived its path before {prev.tag}"
                        " finished publishing"
                    ),
                    f"(#358 seam 5). No tag was minted, so {version} is NOT burned:",
                    (
                        "once the in-flight publish is complete, refresh the"
                        " derivation via"
                    ),
                    "the Release-PR leg (a push to the default branch, or the",
                    "release-published trigger) and re-run this job on the refreshed",
                    "release commit.",
                ],
            )
            raise StoppedError(1)


def mint(tag: str, version: str) -> None:
    """Sign the tag with gitsign and push it.

    Raises:
        StoppedError: the tag could not be signed, or its push failed.

    """
    git(
        "-c",
        "gpg.format=x509",
        "-c",
        f"gpg.x509.program={typed_std.on_path('gitsign')}",
        "-c",
        "gitsign.rekorMode=offline",
        "tag",
        "-s",
        tag,
        "-m",
        tag,
    )
    sys.stdout.flush()
    push = subprocess.run(
        [typed_std.on_path("git"), "push", "origin", tag],
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if push.returncode != 0 and WORKFLOW_REFUSAL in push.stderr:
        git("tag", "-d", tag)
        findings.finding(
            "",
            f"the push of {tag} was refused: a workflow-changing commit reached"
            " the default branch after the release commit, so its workflow files"
            " differ from the release commit's, and GitHub will not let the"
            f" tag-mint App create a ref that would change them. {tag} has not"
            f" been minted and {version} is not spent. Land one change on the"
            " default branch that makes its workflow files equal to the release"
            " commit's again (the commit that moved them, reverted), then re-run"
            " this job (docs/runbook.md).",
            annotate=True,
        )
        raise StoppedError(1)
    sys.stderr.write(push.stderr)
    sys.stderr.flush()
    if push.returncode != 0:
        raise StoppedError(push.returncode)
    print(f"pushed {tag} (signed)", flush=True)


def tag_release(plan_path: Path) -> None:
    """Resume, or derive the plan, check it, mint the tag and cut the draft.

    Raises:
        StoppedError: a refusal or a failed step, with the step's status.

    """
    already = resumed()
    if already:
        print(f"already minted, nothing to do: {already}", flush=True)
        return
    repo = os.environ["GITHUB_REPOSITORY"]
    plan = derive(plan_path, repo)
    version, tag = field(plan, "version"), field(plan, "tag")
    if not tag or not version:
        refuse("the plan names no tag to mint", plan)
    if refusals(plan):
        refuse("the release plan refuses:", plan)
    subject = field(plan, "commit", "subject")
    head_subject = git("log", "-1", "--pretty=%s")
    if not head_subject.startswith(subject):
        findings.finding(
            "",
            f"HEAD is not the release commit for {tag}",
            [f"expected: {subject}", f"subject:  {head_subject}"],
        )
        raise StoppedError(1)
    check_upgrade_paths(repo, tag, version)
    mint(tag, version)
    sys.stdout.flush()
    draft = subprocess.run(
        [
            typed_std.on_path("gh"),
            "release",
            "create",
            tag,
            "--draft",
            "--title",
            tag,
            "--notes-file",
            "-",
        ],
        input=field(plan, "notes") + "\n",
        text=True,
        check=False,
    )
    if draft.returncode != 0:
        raise StoppedError(draft.returncode)
    print(f"created draft release {tag}", flush=True)


def main(argv: list[str]) -> int:
    """Tag the release commit and cut its draft release.

    Returns:
        The step's exit status.

    """
    argparse.ArgumentParser(
        prog="belt tag-release",
        description="Tag the merged Release PR and cut its draft release",
    ).parse_args(argv)
    if not os.environ.get("GITHUB_REPOSITORY"):
        findings.finding("", "GITHUB_REPOSITORY must be set")
        return 1
    try:
        with tempfile.TemporaryDirectory() as scratch:
            tag_release(Path(scratch) / "tag-plan.json")
    except StoppedError as stopped:
        return stopped.status
    return 0
