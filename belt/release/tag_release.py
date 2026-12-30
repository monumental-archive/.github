"""Tag the merged Release PR and cut its draft release (release phase 1).

`belt tag-release` is release phase 1, step 2: where the default branch
holds a release commit without a tag, it cuts the draft release and
tags that commit. It publishes nothing:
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

THE BRANCH IS ASKED, NOT THE EVENT (#3008). Whether a release commit has
its tag is a fact about the branch, and one run's event is no reliable
witness of it: the merge queue pushes several entries as one update, a
pending run is replaced by a newer one, and a workflow_dispatch runs at
the branch's tip. So every run looks, and whichever finds the release
commit awaiting a tag tags it: the last first-parent commit that wrote
CHANGELOG.md, when no release tag contains it and it is a release commit
(below). Only the last writer, never every untagged one: a release
commit that a later revert took back must not be tagged. The commit is
checked out before its plan is derived, because a plan covers the
history up to HEAD.

NOTHING AWAITING IS A SUCCESS, said in one line. Most runs find nothing
to tag, and a release path that reds when it should no-op is what trains
people to re-run past red (#864).

A REFUSED PLAN is reported as one (#864): the job went red carrying
stele's message and nothing of this step's, so a refused plan could not
be told from a crashed binary. stele's exit status is the one signal:
it refuses with a non-zero exit, and a refused plan is never read
(#2310).

ONLY A RELEASE COMMIT IS TAGGED. Any other commit that writes the
changelog would otherwise mint a tag for a version whose manifests were
never prepared. The subject compared against is the plan's own
rendering, so the test and the commit that passes it come from one
template.

THE PGRX UPGRADE PATH (seam 5 of #358). The path is derived on the
Release PR against the release published at derivation time, and the PR
machinery runs before the previous release's publish has finished, so a
PR derived inside that window starts its path from a version about to be
superseded, and the publish guard (build-pgrx-extension.yml) would find
it only after this tag exists, burning an immutable version number
(release-lab v0.24.3). This is the same check at the last reversible
moment: a stale derivation refuses the MINT, and nothing burns. The
missing path is a file of the release commit, which no later commit
changes, so the recovery is to revert that commit: the Release PR is
then regenerated with a path derived against what is published now
(#3033). The predecessor is belt/release/pgrx/previous_release.py's
(#1592). It is here rather than in the plan because it compares a
derived file against what a DIFFERENT release published, which the plan
has no reach into. No control files, or no installable predecessor,
pass.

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
(#165). A workflow-changing commit merged after the release commit makes
the push refusable until the default branch's workflow files equal the
release commit's again (edtf v1.3.5: refused twice); the next run after
that tags it. A refused push mints nothing and spends nothing, so the
local tag is dropped with it. Any other push failure keeps git's own
output and status.

THE DRAFT COMES FIRST, THE TAG LAST (#3043). The tag is the irreversible
act: it spends the version and starts phase 2, which needs the draft to
be there, and once it exists no run looks at the commit again. So
nothing follows the push, and a run that stops anywhere before it leaves
the commit awaiting its tag for the next run to finish. That run finds
the draft in the release listing and brings its notes up to date: a
second `gh release create` for the same tag would make a second draft.
The draft names no target. GitHub does not use one once the tag exists,
and a target whose workflow files differ from the default branch's needs
the permission the App does not hold.

THE DRAFT'S NOTES are the plan's changelog section, the text reviewers
approved in the Release PR. Draft, always: immutability
applies when a release is published, so a release made public now could
never receive phase 2's assets, and a phase 2 that dies leaves nothing
public.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from belt import (
    decoded,
    findings,
    inputs,
    pinned,
    stele_derive,
    tracked,
    workflow_command,
)
from belt.release.pgrx import previous_release

CHANGELOG = "CHANGELOG.md"
WORKFLOW_REFUSAL = "refusing to allow a GitHub App to create or update workflow"


def told(what: str, command: list[str]) -> str:
    """Ask git for `what`, as text.

    A git that fails is `tracked.answer`'s refusal.

    Returns:
        What it printed.

    Raises:
        findings.RefusedError: git printed what is not UTF-8.

    """
    printed = tracked.answer(what, command)
    try:
        return decoded.load_text(printed)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"could not {what}: git's answer is {err}"
        ) from None


def untagged_writer() -> tuple[str, str] | None:
    """Find the last commit to write the changelog, unless it has its tag.

    Returns:
        The commit and its subject; None, said in one line, when no
        commit wrote the changelog or a release tag contains the last.

    """
    command = ["log", "-1", "--first-parent", "--format=%H %s", "--", CHANGELOG]
    written = told(f"find what wrote {CHANGELOG}", command)
    if not written:
        workflow_command.say(f"nothing awaits a tag: no commit wrote {CHANGELOG}")
        return None
    commit, _, subject = written.removesuffix("\n").partition(" ")
    command = ["tag", "--contains", commit, "v[0-9]*"]
    tags = told("list the release tags", command).split()
    if tags:
        workflow_command.say(
            f"nothing awaits a tag: {commit}, the last commit to write"
            f" {CHANGELOG}, is in {', '.join(tags)}"
        )
        return None
    return commit, subject


def derive(plan: Path, repo: str) -> dict[str, object]:
    """Derive the release plan from the local history.

    Returns:
        The plan document.

    Raises:
        findings.RefusedError: stele refused the plan; its refusal is
            printed above. A plan file may exist after a refusal; it is
            not read.

    """
    done = subprocess.run(
        [
            pinned.tool("stele"),
            "derive",
            "release-plan",
            "--git-dir",
            ".",
            *stele_derive.version_args(),
            *stele_derive.notes_args(repo),
            "--out",
            str(plan),
        ],
    )
    if done.returncode != 0:
        raise findings.RefusedError(
            "the release plan was refused — see the refusal above",
            [
                "Nothing was minted and no version was spent. A 'tag-taken'",
                "refusal means the namespace already carries this version:",
                "the release is done, or the tag was minted outside this job.",
            ],
        )
    return decoded.as_object(decoded.json_file(plan), "the release plan")


def field(document: dict[str, object], *path: str) -> str:
    """Read a string of the plan, as `jq -r '.a.b // ""'` would.

    Returns:
        The string; empty where the field is absent or not a string.

    """
    value: object = document
    for key in path:
        value = value.get(key) if decoded.is_object(value) else None
    return value if isinstance(value, str) else ""


def is_release_commit(plan: dict[str, object], subject: str) -> bool:
    """Judge by its subject whether a commit is the one its plan describes.

    Returns:
        Whether the plan is a release whose commit subject opens `subject`.

    Raises:
        findings.RefusedError: the plan is a release and names no commit
            subject, so any commit would pass.

    """
    if plan.get("release") is not True:
        return False
    expected = field(plan, "commit", "subject")
    if not expected:
        raise findings.RefusedError("the plan names no release commit")
    return subject.startswith(expected)


def check_upgrade_paths(repo: str, tag: str, version: str) -> None:
    """Refuse the mint where a pgrx extension has no path from its predecessor.

    Raises:
        findings.RefusedError: the listing could not be read, or a path
            is missing.

    """
    controls = tracked.tracked("*.control")
    if not controls:
        return
    status, rows = previous_release.listing(repo)
    if status != 0:
        _, name = previous_release.control_parts(controls[0])
        raise findings.RefusedError(
            f"refusing to mint {tag} — the release listing could not be read",
            [f"to find {name}'s predecessor; nothing was minted, re-run this job."],
        )
    for control in controls:
        sql_dir, name = previous_release.control_parts(control)
        graph = previous_release.upgrade_graph(sql_dir, name)
        prev = previous_release.predecessor(rows, graph, name, version)
        if prev is None:
            continue
        upgrade = f"{Path(control).parent}/sql/{name}--{prev.version}--{version}.sql"
        if not Path(upgrade).is_file():
            raise findings.RefusedError(
                f"refusing to mint {tag} — no upgrade path {upgrade}"
                f" from published {prev.version} ({prev.tag})",
                [
                    f"The Release PR derived its path before {prev.tag} was published",
                    f"(#358 seam 5). No tag was minted, so {version} is NOT burned:",
                    "revert the release commit in one pull request. The Release PR is",
                    "then regenerated from the default branch, with a path derived",
                    "against what is published now (docs/runbook.md).",
                ],
            )


def draft(repo: str, tag: str, notes: str) -> None:
    """Make the tag's draft release, or bring an earlier run's up to date.

    Raises:
        findings.RefusedError: a published release already names the tag.

    """
    named = subprocess.run(
        [
            pinned.tool("gh"),
            "api",
            "--paginate",
            f"repos/{repo}/releases",
            "--jq",
            f'.[] | select(.tag_name == "{tag}") | .draft',
        ],
        stdout=subprocess.PIPE,
        check=True,
    ).stdout.split()
    if b"false" in named:
        raise findings.RefusedError(
            f"refusing to mint {tag} — a published release already names it",
            ["This job publishes nothing, so that release was made outside it."],
        )
    if named:
        verb, done = ["edit", tag], "updated"
    else:
        verb, done = ["create", tag, "--draft", "--title", tag], "created"
    subprocess.run(
        [pinned.tool("gh"), "release", *verb, "--notes-file", "-"],
        input=notes,
        text=True,
        check=True,
    )
    workflow_command.say(f"{done} draft release {tag}")


def mint(tag: str, version: str) -> None:
    """Sign the tag with gitsign and push it.

    Raises:
        findings.RefusedError: gitsign is not on PATH, or the push
            failed.

    """
    gitsign = shutil.which("gitsign")
    if gitsign is None:
        raise findings.RefusedError(
            f"gitsign is not on PATH, so {tag} cannot be signed; nothing was minted"
        )
    tracked.answer(
        f"sign {tag}",
        [
            "-c",
            "gpg.format=x509",
            "-c",
            f"gpg.x509.program={gitsign}",
            "-c",
            "gitsign.rekorMode=offline",  # pragma: no mutate -- git reads a config key in any case
            "tag",
            "-s",
            tag,
            "-m",
            tag,
        ],
    )
    argv = ["git", "push", "origin", tag]
    push = subprocess.run(argv, stderr=subprocess.PIPE)
    said = decoded.shown_text(push.stderr)
    if push.returncode != 0 and WORKFLOW_REFUSAL in said:
        tracked.answer(f"drop the local tag {tag}", ["tag", "-d", tag])
        raise findings.RefusedError(
            f"the push of {tag} was refused: a workflow-changing commit reached"
            " the default branch after the release commit, so its workflow files"
            " differ from the release commit's, and GitHub will not let the"
            f" tag-mint App create a ref that would change them. {tag} has not"
            f" been minted and {version} is not spent. Land one change on the"
            " default branch that makes its workflow files equal to the release"
            " commit's again (the commit that moved them, reverted); the next run"
            " of the release workflow then tags it (docs/runbook.md).",
            annotate=True,
        )
    workflow_command.say_lines(said, stream=sys.stderr)
    if push.returncode != 0:
        raise findings.RefusedError(
            f"{' '.join(argv)} exited {push.returncode}", status=push.returncode
        )
    workflow_command.say(f"pushed {tag} (signed)")


def tag_release(repo: str, plan_path: Path) -> None:
    """Cut the draft of the release commit awaiting a tag, then tag it.

    Raises:
        findings.RefusedError: a refusal or a failed step, with the
            step's status.

    """
    writer = untagged_writer()
    if writer is None:
        return
    commit, subject = writer
    tracked.answer(f"check out {commit}", ["checkout", "--quiet", commit])
    plan = derive(plan_path, repo)
    if not is_release_commit(plan, subject):
        workflow_command.say(
            f"nothing awaits a tag: {commit}, the last commit to write"
            f" {CHANGELOG}, is not a release commit: {subject}"
        )
        return
    version, tag = field(plan, "version"), field(plan, "tag")
    if not tag or not version or "\0" in tag:
        raise findings.RefusedError("the plan names no tag to mint")
    check_upgrade_paths(repo, tag, version)
    draft(repo, tag, field(plan, "notes") + "\n")
    mint(tag, version)


def main(argv: list[str]) -> int:
    """Cut the draft of the release commit awaiting a tag, then tag it.

    An input not set is the reader's refusal, before any other act.

    Returns:
        The step's exit status.

    """
    argparse.ArgumentParser(
        prog="belt tag-release",
        description="Tag the merged Release PR and cut its draft release",
    ).parse_args(argv)
    repo = inputs.required("GITHUB_REPOSITORY")
    try:
        with tempfile.TemporaryDirectory() as scratch:
            tag_release(
                repo,
                Path(
                    scratch,
                    "tag-plan.json",  # pragma: no mutate -- only stele, handed the path, reads the name
                ),
            )
    except subprocess.CalledProcessError as failed:
        return failed.returncode
    return 0
