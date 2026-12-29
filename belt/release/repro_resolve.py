"""Resolve the latest release a reproducibility audit rebuilds.

`repro-check.yml`'s "Read the latest release" step calls this as its
one command (#1386); before that it was a 35-line `run:` block. The
behaviour is the block's, ported, and every message keeps its wording.

INPUTS. `GITHUB_REPOSITORY`, `GITHUB_OUTPUT`, and the `GH_TOKEN` the
`gh` CLI reads. OUTPUTS, to `GITHUB_OUTPUT`: `checksums` (the release's
`checksums.txt`), `manifest` (its evidence manifest, or empty), `tag`
and `version`.

WHICH ARTIFACTS A CLASS BUILT is the release's own answer, and it lives
in the evidence manifest's per-entry typing (stele#185). It is fetched
best-effort because not every release has one to give: a release older
than the manifest, or one below the schema that types entries, carries
no answer — schema 1 has no `entries` key at all.

Such a manifest is NOT handed on. Its build-subject population is zero,
which seals CANNOT_JUDGE and exits non-zero, filing a false issue of a
new shape (measured: exit 4). A release that cannot answer keeps the
whole-release comparison it shipped under, and the verdict says so.
Same reasoning, same schema-1 case, as `attach_publish.py`'s resume
guard.

stdlib only.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import subprocess

from belt import decoded, findings, inputs, pinned, workflow_command

CHECKSUMS = pathlib.Path("checksums.txt")
MANIFEST = pathlib.Path("evidence-manifest.json")
# git refuses a blank or a control character in a ref, so a tag holds none.
RELEASE_TAG = re.compile(r"v[0-9]\S*")


def document(path: pathlib.Path) -> object:
    """Read the evidence manifest.

    Returns:
        Its document.

    Raises:
        findings.RefusedError: it is not JSON.

    """
    try:
        return decoded.json_file(path)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            str(err), subject=err.subject, annotate=True
        ) from err


def types_its_entries(doc: object) -> bool:
    """Say whether a manifest names its first entry, the typing the step reads.

    The step's jq read `.entries[0].name // empty`: a name that is
    null, false or empty printed nothing, so it types nothing.

    Returns:
        True when the first entry is an object with such a name.

    Raises:
        findings.RefusedError: The manifest is not a JSON object, or its
            entries are not a list.

    """
    if not decoded.is_object(doc):
        raise findings.RefusedError(f"{MANIFEST} is not a JSON object", annotate=True)
    entries = doc.get("entries") or []
    # Entries that are not a list type nothing; `{"entries": true}` and
    # `{"entries": {"": null}}` died here as a TypeError and a KeyError
    # (#1556).
    if not decoded.is_array(entries):
        raise findings.RefusedError(
            f"{MANIFEST} is not an evidence manifest: its entries are not a list",
            annotate=True,
        )
    first = entries[0] if entries else None
    name = first.get("name") if decoded.is_object(first) else None
    if isinstance(name, str):
        return bool(name)
    return name is not None and name is not False


def output(name: str, value: str) -> str:
    """Render a value of several lines as the runner reads one back.

    The runner reads to the first line that is the delimiter, so the
    delimiter is one the value does not hold.

    Returns:
        The lines for `GITHUB_OUTPUT`.

    """
    delimiter = f"{name.upper()}_EOF"
    while delimiter in value:
        delimiter += "_"
    return f"{name}<<{delimiter}\n{value}\n{delimiter}\n"


def resolve(repo: str) -> tuple[str, str]:
    """Download the latest release's checksums and typed manifest.

    A `gh` that fails ends the step with its status; the manifest's
    download is best-effort, its failure unread and its stderr dropped.

    Returns:
        The tag, and the lines to append to `GITHUB_OUTPUT`.

    Raises:
        findings.RefusedError: The latest release is not a v* release, or
            it has no checksums to prove against.

    """
    named = subprocess.run(
        [
            pinned.tool("gh"),
            "release",
            "view",
            "--repo",
            repo,
            "--json",
            "tagName",
            "--jq",
            ".tagName",
        ],
        check=True,
        stdout=subprocess.PIPE,
    ).stdout
    tag = decoded.load_text(named).strip()
    if not RELEASE_TAG.fullmatch(tag):
        raise findings.RefusedError(
            f"latest release tag {tag} is not a v* release", annotate=True
        )
    subprocess.run(
        [
            pinned.tool("gh"),
            "release",
            "download",
            tag,
            "--repo",
            repo,
            "--pattern",
            "checksums.txt",
            "--output",
            str(CHECKSUMS),
        ],
        check=True,
    )
    if not CHECKSUMS.is_file() or CHECKSUMS.stat().st_size == 0:
        raise findings.RefusedError(
            f"release {tag} has no checksums.txt — nothing to prove against",
            annotate=True,
        )
    subprocess.run(
        [
            pinned.tool("gh"),
            "release",
            "download",
            tag,
            "--repo",
            repo,
            "--pattern",
            "evidence-manifest.json",
            "--output",
            str(MANIFEST),
        ],
        stderr=subprocess.DEVNULL,
    )
    stated = MANIFEST.is_file() and MANIFEST.stat().st_size > 0
    if stated and types_its_entries(document(MANIFEST)):
        handed = decoded.text_file(
            MANIFEST
        ).rstrip(
            "\n",  # pragma: no mutate -- a JSON object never ends in X: only its newlines go
        )
        workflow_command.notice(
            f"{tag} types its entries — the rebuilt class scopes the population"
        )
    else:
        handed = ""
        workflow_command.notice(
            f"{tag} carries no per-class typing — judging every build subject"
            " it published"
        )
    checksums = decoded.text_file(CHECKSUMS)
    return tag, (
        f"{output('checksums', checksums.removesuffix('\n'))}"
        f"{output('manifest', handed)}"
        f"tag={tag}\n"
        f"version={tag.removeprefix('v')}\n"
    )


def main(argv: list[str]) -> int:
    """Resolve the release and hand its facts to the next jobs.

    A release that cannot be resolved is refused, as is an input not
    set, and the launcher writes the refusal.

    Returns:
        The step's exit status: 0 resolved, else `gh`'s.

    """
    argparse.ArgumentParser(
        prog="belt repro-resolve",
        description="Resolve the release and hand its facts to the next jobs",
    ).parse_args(argv)
    try:
        tag, outputs = resolve(inputs.required("GITHUB_REPOSITORY"))
    except subprocess.CalledProcessError as failed:
        return failed.returncode
    with pathlib.Path(inputs.required("GITHUB_OUTPUT")).open("a") as out:
        out.write(outputs)
    workflow_command.notice(f"proving {tag} reproduces")
    return 0
