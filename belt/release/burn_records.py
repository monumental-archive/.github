"""Read the org's burn records, and complete them once a fix publishes (#1948).

    belt burn-records tags
    belt burn-records fix-forward

A burn record is a draft release whose body carries the marker
`belt record-draft` writes on a burn (belt/release/record_draft.py). A
rehearsal's draft, a release in flight and a published release are none.

- `tags` prints the burned tags, comma-separated, on one line, empty
  where there are none, and writes them to `GITHUB_OUTPUT` as `tags`
  when that is set. `belt prepare-release` hands them to the plan, which
  always releases after a tag that never published.
- `fix-forward` completes each record still pending: its `Fixed forward
  in:` line names the lowest version published above the burn, and
  nothing else of the body changes. A burn with none above it stays
  pending. Only tags of the form `vX.Y.Z` are compared.

Both read one listing of the repository's releases, and a listing that
fails is a refusal, never an empty answer. GitHub leaves drafts out of
the listing, without a word, for a token not entitled to them (#604),
so both run with the tag-mint App's `contents: write` token.

INPUTS, from the environment: `REPO` (default `GITHUB_REPOSITORY`),
`GITHUB_OUTPUT`, and `GH_TOKEN`, which `gh` reads.
"""

from __future__ import annotations

import argparse
import os
import re
from dataclasses import dataclass
from pathlib import Path

from belt import audit_drafts, decoded, findings, inputs
from belt.release import forge, record_draft

BURN = f"{record_draft.MARKER} burn -->"
_PENDING = re.compile(
    rf"^{re.escape(record_draft.FIXED_IN)}{record_draft.PENDING}[^\r\n]*", re.MULTILINE
)
_VERSION = re.compile(r"v([0-9]+)\.([0-9]+)\.([0-9]+)")


class Args(argparse.Namespace):
    """The command's one argument, typed as parsed."""

    mode: str


@dataclass(frozen=True)
class Release:
    """One release of the listing, as far as a burn is judged by it."""

    tag: str
    burned: bool
    published: bool
    body: str


def releases(repo: str) -> list[Release]:
    """Read the repository's releases, drafts among them.

    Returns:
        Each release, in the listing's order.

    """
    endpoint = f"repos/{repo}/releases"
    found: list[Release] = []
    for item in audit_drafts.listed(endpoint):
        notes = item.get("body")
        body = "" if notes is None else decoded.as_str(notes, endpoint)
        found.append(
            Release(
                tag=decoded.as_str(item.get("tag_name"), endpoint),
                burned=item.get("draft") is True and BURN in body,
                published=item.get("draft") is False
                and item.get("prerelease") is False,
                body=body,
            )
        )
    return found


def version(tag: str) -> tuple[int, ...] | None:
    """Read a tag's version, to be compared as integers.

    Returns:
        Its three numbers; None for a tag not of the form `vX.Y.Z`.

    """
    found = _VERSION.fullmatch(tag)
    return None if found is None else tuple(int(part) for part in found.groups())


def fix(burn: Release, found: list[Release]) -> str | None:
    """Find the release that fixed a burn forward.

    Returns:
        The tag of the lowest version published above the burn's; None
        where there is none.

    """
    own = version(burn.tag)
    if own is None:
        return None
    above = [
        (number, release.tag)
        for release in found
        if release.published
        and (number := version(release.tag)) is not None
        and number > own
    ]
    return min(above)[1] if above else None


def tags(repo: str) -> None:
    """Say which tags burned."""
    burned = ",".join(release.tag for release in releases(repo) if release.burned)
    print(burned)
    outputs = os.environ.get("GITHUB_OUTPUT")
    if outputs:
        with Path(outputs).open("a") as out:
            out.write(f"tags={burned}\n")


def fix_forward(repo: str) -> None:
    """Complete each pending burn record a published version has fixed.

    Raises:
        findings.RefusedError: a record could not be written, with the
            failing edit's status.

    """
    found = releases(repo)
    for burn in found:
        if not burn.burned or not _PENDING.search(burn.body):
            continue
        where = f"{repo}@{burn.tag}"
        fixed = fix(burn, found)
        if fixed is None:
            print(f"burn-records: {where} stays pending, nothing published above it")
            continue
        line = f"{record_draft.FIXED_IN}{fixed}"
        edit = forge.gh(
            "release",
            "edit",
            burn.tag,
            "--repo",
            repo,
            "--notes-file",
            "-",
            stdin=_PENDING.sub(line, burn.body, count=1).encode(),
        )
        if edit.returncode != 0:
            raise findings.RefusedError(
                f"could not complete the record of {where}", status=edit.returncode
            )
        print(f"burn-records: {where} fixed forward in {fixed}")


def main(argv: list[str]) -> int:
    """Read the burn records, or complete them.

    Returns:
        The exit status, 0: a refusal is the launcher's to end.

    """
    parser = argparse.ArgumentParser(
        prog="belt burn-records",
        description="Read the burn records, or complete the ones a release fixed",
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("tags", help="print the tags that burned")
    modes.add_parser("fix-forward", help="name each pending burn's fix")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    repo = os.environ.get("REPO") or inputs.required("GITHUB_REPOSITORY")
    if args.mode == "tags":
        tags(repo)
    else:
        fix_forward(repo)
    return 0
