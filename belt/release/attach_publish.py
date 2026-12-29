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
import pathlib
import subprocess

from belt import decoded, findings, inputs, pinned, workflow_command
from belt.release import record_draft

DIST = pathlib.Path("dist")
PUBLISHED_CHECKSUMS = "published-checksums.txt"
PUBLISHED_MANIFEST = "published-manifest.json"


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
        findings.RefusedError: The manifest is not a JSON object, or its
            entries are not a list.

    """
    if not path.is_file() or path.stat().st_size == 0:
        return []
    try:
        doc = decoded.json_file(path)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            str(err), subject=err.subject, annotate=True
        ) from err
    if not decoded.is_object(doc):
        raise findings.RefusedError(f"{path} is not a JSON object", annotate=True)
    entries = doc.get("entries") or []
    # A manifest whose entries are not a list types nothing it can be
    # read for; `{"entries": true}` died here as a TypeError (#1556).
    if not decoded.is_array(entries):
        raise findings.RefusedError(
            f"{path} is not an evidence manifest: its entries are not a list",
            annotate=True,
        )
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
        for fields in map(str.split, decoded.lines(decoded.text_file(path)))
        if fields[1:2] == [name]
    ]


def converge(tag: str, repo: str) -> None:
    """Prove a published release's bytes are the rebuilt ones.

    Raises:
        findings.RefusedError: The rebuilt assets differ from the
            published ones.

    """
    download = ("release", "download", tag, "--repo", repo, "--pattern")
    subprocess.run(
        [
            pinned.tool("gh"),
            *download,
            "checksums.txt",
            "--output",
            PUBLISHED_CHECKSUMS,
        ],
        check=True,
    )
    # Best-effort, its status unread: a release older than the manifest
    # has none, and an absent manifest types nothing.
    subprocess.run(
        [
            pinned.tool("gh"),
            *download,
            "evidence-manifest.json",
            "--output",
            PUBLISHED_MANIFEST,
        ],
        stderr=subprocess.DEVNULL,
    )
    published = pathlib.Path(PUBLISHED_CHECKSUMS)
    rebuilt = DIST / "checksums.txt"
    typed = build_subjects(pathlib.Path(PUBLISHED_MANIFEST))
    subjects = [name for name in typed if name]
    if not subjects:
        if subprocess.run(["diff", "-u", str(published), str(rebuilt)]).returncode:
            raise findings.RefusedError(
                f"{tag} is published and immutable but the rebuilt assets differ"
                " from the published set — this is not a resume",
                annotate=True,
            )
    else:
        differing = []
        for name in subjects:
            was = digests(published, name)
            if not was or was != digests(rebuilt, name):
                differing.append(name)
        if differing:
            raise findings.RefusedError(
                f"{tag} is published and immutable but these build subjects differ"
                f" from the published bytes: {' '.join(differing)} — this is not a"
                " resume",
                annotate=True,
            )
    workflow_command.notice(
        f"{tag} already published; build subjects verified identical, converging"
    )


def publish(tag: str, repo: str, *, dry_run: bool) -> None:
    """Upload the assets to the draft, then publish it or keep it.

    A rehearsal whose record cannot be written is refused by the
    recorder, before any warning claims the draft.
    """
    assets = sorted(str(p) for p in DIST.iterdir() if not p.name.startswith("."))
    subprocess.run(
        [
            pinned.tool("gh"),
            "release",
            "upload",
            tag,
            *assets,
            "--clobber",
            "--repo",
            repo,
        ],
        check=True,
    )
    if dry_run:
        server = inputs.required("GITHUB_SERVER_URL")
        run_id = inputs.required("GITHUB_RUN_ID")
        record_draft.record(
            record_draft.Draft(
                repo=repo,
                tag=tag,
                kind="rehearsal",
                run_url=f"{server}/{repo}/actions/runs/{run_id}",
            )
        )
        workflow_command.warning(f"rehearsal: {tag} left as a draft, nothing published")
        return
    # Publishing is the commitment point. Immutable releases apply at
    # publish, and GitHub mints its own release attestation binding tag,
    # commit and asset digests at the same moment.
    subprocess.run(
        [pinned.tool("gh"), "release", "edit", tag, "--draft=false", "--repo", repo],
        check=True,
    )
    workflow_command.notice(f"published {tag}")


def main(argv: list[str]) -> int:
    """Attach and publish, or converge on a published release.

    A refusal (an input not set, rebuilt assets that differ, a manifest
    that cannot be read, a rehearsal's record that cannot be written) is
    the launcher's to write.

    Returns:
        The step's exit status: a failing `gh`'s own, else 0.

    """
    argparse.ArgumentParser(
        prog="belt attach-publish",
        description="Attach and publish, or converge on a published release",
    ).parse_args(argv)
    tag, repo = inputs.required("TAG"), inputs.required("GITHUB_REPOSITORY")
    dry_run = inputs.required("DRY_RUN") == "true"
    try:
        draft = subprocess.run(
            [
                pinned.tool("gh"),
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
        else:
            publish(tag, repo, dry_run=dry_run)
    except subprocess.CalledProcessError as err:
        return err.returncode
    return 0
