"""Attach a release's assets and publish it, or converge on a resume.

`attach-release.yml`'s "Attach and publish" step calls this as its one
command (#1386); before that it was a 49-line `run:` block. The
behaviour is the block's, ported, and every message keeps its wording.

INPUTS. From the environment, as the step sets them: `TAG`, `DRY_RUN`,
`GITHUB_REPOSITORY`, `GITHUB_SERVER_URL`, `GITHUB_RUN_ID`, and the
`GH_TOKEN` the `gh` CLI reads. The assets are `dist/` under the working
directory, and `dist/checksums.txt` is their digest list.

A PUBLISHED RELEASE CONVERGES, NEVER CLOBBERS (#316, found on v1.20.0's
first mint). The DOI job runs after publish, so a mint-only failure is
re-dispatched into a release that is already published and immutable,
where `--clobber`'s delete is refused with a 422 and the resume dies
before reaching the one job that failed. So a published release proves
the rebuilt bytes equal the published bytes and passes through; a
mismatch is a real failure, not a resume.

What must be identical is the BUILD SUBJECTS, and which assets those
are is the published evidence manifest's own typing to say (stele#156).
Comparing every asset made a resume impossible whenever an evidence
document legitimately differed: a Sigstore signature embeds a fresh
timestamp and certificate on every signing, and an SBOM exported live
from the forge's dependency graph can change too (measured on v1.44.1's
duplicate tag push, where the resume could never converge). A release
published before entries were typed (schema 1 carries no `entries`)
has no answer to give, so the whole-set comparison stands for it.

A REHEARSAL STAYS A DRAFT and says so (#597): to anyone reading the
releases page a kept draft is indistinguishable from a burn, which is
how the org accumulated thirty-two drafts nobody could classify. The
reason is known here and nowhere later, so `belt record-draft`'s writer
puts it down here, in process.

stdlib only.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess

from belt import decoded, findings, workflow_command
from belt.release import record_draft

DIST = pathlib.Path("dist")
PUBLISHED_CHECKSUMS = "published-checksums.txt"
PUBLISHED_MANIFEST = "published-manifest.json"


class StepError(Exception):
    """A refusal: the message is printed as the step's error."""


def raw(value: object) -> str:
    """Render a JSON value the way `jq -r` prints it.

    Returns:
        A string as itself; anything else as its JSON.

    """
    return value if isinstance(value, str) else json.dumps(value)


def build_subjects(path: pathlib.Path) -> list[str]:
    """Name the build subjects a published evidence manifest types.

    Returns:
        Each `build-subject` entry's name; none for an absent, empty or
        untyped manifest.

    Raises:
        StepError: The manifest is not a JSON object, or its entries
            are not a list.

    """
    if not path.is_file() or path.stat().st_size == 0:
        return []
    try:
        doc = decoded.load_json(path.read_bytes())
    except decoded.UndecodableError as err:
        msg = f"{path} is not JSON: {err}"
        raise StepError(msg) from err
    if not decoded.is_object(doc):
        msg = f"{path} is not a JSON object"
        raise StepError(msg)
    entries = doc.get("entries") or []
    # A manifest whose entries are not a list types nothing it can be
    # read for; `{"entries": true}` died here as a TypeError (#1556).
    if not decoded.is_array(entries):
        msg = f"{path} is not an evidence manifest: its entries are not a list"
        raise StepError(msg)
    return [
        raw(entry.get("name"))
        for entry in entries
        if decoded.is_object(entry) and entry.get("type") == "build-subject"
    ]


def digests(path: pathlib.Path, name: str) -> list[str]:
    """Every digest a `sha256sum` list records for one asset name.

    A line names its asset in its second field, as the step's `awk`
    read it.

    Returns:
        The digests, in the list's order; none when the name is absent.

    """
    return [
        fields[0]
        for fields in map(str.split, decoded.load_text(path.read_bytes()).splitlines())
        if fields[1:2] == [name]
    ]


def converge(tag: str, repo: str) -> None:
    """Prove a published release's bytes are the rebuilt ones.

    Raises:
        StepError: The rebuilt assets differ from the published ones.

    """
    download = ("release", "download", tag, "--repo", repo, "--pattern")
    subprocess.run(
        ["gh", *download, "checksums.txt", "--output", PUBLISHED_CHECKSUMS],
        check=True,
    )
    # Best-effort, its status unread: a release older than the manifest
    # has none, and an absent manifest types nothing.
    subprocess.run(
        ["gh", *download, "evidence-manifest.json", "--output", PUBLISHED_MANIFEST],
        stderr=subprocess.DEVNULL,
    )
    published = pathlib.Path(PUBLISHED_CHECKSUMS)
    rebuilt = DIST / "checksums.txt"
    typed = build_subjects(pathlib.Path(PUBLISHED_MANIFEST))
    subjects = [name for name in typed if name]
    if not subjects:
        if subprocess.run(["diff", "-u", str(published), str(rebuilt)]).returncode:
            msg = (
                f"{tag} is published and immutable but the rebuilt assets differ"
                " from the published set — this is not a resume"
            )
            raise StepError(msg)
    else:
        differing = []
        for name in subjects:
            was = digests(published, name)
            if not was or was != digests(rebuilt, name):
                differing.append(name)
        if differing:
            msg = (
                f"{tag} is published and immutable but these build subjects differ"
                f" from the published bytes: {' '.join(differing)} — this is not a"
                " resume"
            )
            raise StepError(msg)
    workflow_command.notice(
        f"{tag} already published; build subjects verified identical, converging"
    )


def publish(tag: str, repo: str, *, dry_run: bool) -> int:
    """Upload the assets to the draft, then publish it or keep it.

    Returns:
        The step's exit status: the rehearsal recorder's, or 0.

    """
    assets = sorted(str(p) for p in DIST.iterdir() if not p.name.startswith("."))
    subprocess.run(
        ["gh", "release", "upload", tag, *assets, "--clobber", "--repo", repo],
        check=True,
    )
    if dry_run:
        server, run_id = os.environ["GITHUB_SERVER_URL"], os.environ["GITHUB_RUN_ID"]
        status = record_draft.record(
            record_draft.Draft(
                repo=repo,
                tag=tag,
                kind="rehearsal",
                run_url=f"{server}/{repo}/actions/runs/{run_id}",
            )
        )
        if status == 0:
            workflow_command.warning(
                f"rehearsal: {tag} left as a draft, nothing published"
            )
        return status
    # Publishing is the commitment point. Immutable releases apply at
    # publish, and GitHub mints its own release attestation binding tag,
    # commit and asset digests at the same moment.
    subprocess.run(
        ["gh", "release", "edit", tag, "--draft=false", "--repo", repo], check=True
    )
    workflow_command.notice(f"published {tag}")
    return 0


def main(argv: list[str]) -> int:
    """Attach and publish, or converge on a published release.

    Returns:
        The step's exit status: 1 refused, a failing `gh`'s own, else
        the recorder's or 0.

    """
    argparse.ArgumentParser(
        prog="belt attach-publish",
        description="Attach and publish, or converge on a published release",
    ).parse_args(argv)
    tag, repo = os.environ["TAG"], os.environ["GITHUB_REPOSITORY"]
    try:
        draft = subprocess.run(
            [
                "gh",
                "release",
                "view",
                tag,
                "--repo",
                repo,
                "--json",
                "isDraft",
                "--jq",
                ".isDraft",
            ],
            check=True,
            stdout=subprocess.PIPE,
        ).stdout.strip()
        if draft == b"false":
            converge(tag, repo)
            return 0
        return publish(tag, repo, dry_run=os.environ.get("DRY_RUN") == "true")
    except StepError as err:
        findings.finding("", str(err), annotate=True)
        return 1
    except subprocess.CalledProcessError as err:
        return err.returncode
