"""Rebuild a caller's latest release by the workflow its own tag holds.

`repro-latest.yml`'s one step (#3855). A schedule runs on the default
branch alone, so the scheduled run starts the same workflow file again
at the tag of the latest release, where `belt repro-resolve` reads which
release it is. It waits for that run and is red with it, so the verdict
is a job of the default branch's run, whose `report` job keeps the
red-check issue. The run at the tag files nothing: the finding gives its
address, where the digests are.

INPUTS. `GITHUB_REPOSITORY`; `GITHUB_WORKFLOW_REF`, which in a called
workflow names the caller's own file; and the `GH_TOKEN` the `gh` CLI
reads, which holds `actions: write`. GitHub starts no run for what a
run's own token does, but for a dispatch.

A `gh` THAT REFUSES TO START THE RUN IS A FINDING, in its own words. A
tag cut before its repository adopted the audit holds no such workflow,
so nothing of its builder is there to rebuild it: red by name until the
next release.

A READ THAT FAILS IS NO VERDICT. The run at the tag goes on whatever the
reads of it do, so one that fails is read again. READS in a row are a
refusal that says so, in `gh`'s words. The verdict is the run's own
`conclusion` and nothing else, so a forge that did not answer never
reads as bytes that differ.

stdlib only.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import time
from pathlib import PurePosixPath

from belt import decoded, findings, inputs, pinned, workflow_command
from belt.release import forge, repro_resolve

# The address of the run `gh workflow run` started, on a line of its own.
RUN = re.compile(r"^https://\S+/actions/runs/[0-9]+$", re.MULTILINE | re.ASCII)

# The seconds between two reads of the run, and how many may fail in a row.
INTERVAL = 30
READS = 5


def latest(repo: str) -> str:
    """Read the tag of a repository's latest release.

    A forge that does not answer is `forge.api`'s refusal, and a tag that
    is no v* release's is `repro_resolve.release_tag`'s.

    Returns:
        The tag.

    """
    tag = forge.api(
        f"read the latest release of {repo}",
        f"repos/{repo}/releases/latest",
        "--jq",
        ".tag_name",
    )
    return repro_resolve.release_tag("latest release tag", tag)


def workflow_file(ref: str) -> str:
    """Name the file of `<owner>/<repo>/<path>@<git ref>`, a workflow's ref.

    Returns:
        The file's name, by which `gh` takes a workflow.

    """
    return PurePosixPath(ref.partition("@refs/")[0]).name


def start(repo: str, file: str, tag: str) -> str:
    """Start a workflow at a tag.

    Returns:
        The address of the run `gh` says it started, which ends in its id.

    Raises:
        findings.RefusedError: `gh` refused, in its words, or named no run.

    """
    done = subprocess.run(
        [
            pinned.tool("gh"),
            "workflow",
            "run",
            file,
            "--repo",
            repo,
            "--ref",
            tag,
        ],
        capture_output=True,
    )
    if done.returncode != 0:
        words = decoded.shown_text(done.stderr).strip()
        raise findings.RefusedError(
            f"{tag} cannot be rebuilt by its own workflow: {words}", annotate=True
        )
    named = RUN.search(decoded.shown_text(done.stdout))
    if named is None:
        raise findings.RefusedError(
            f"{tag}: gh started the rebuild and named no run", annotate=True
        )
    return named[0]


class UnreadError(Exception):
    """One read of the run that gave no answer, `str()` saying why."""


def conclusion(repo: str, address: str) -> str | None:
    """Read once how the run at an address ended.

    Returns:
        Its conclusion, or None while it runs.

    Raises:
        UnreadError: `gh` refused, or its answer is not a run's.

    """
    done = subprocess.run(
        [
            pinned.tool("gh"),
            "run",
            "view",
            address.rpartition("/")[2],
            "--repo",
            repo,
            "--json",
            "status,conclusion",
        ],
        capture_output=True,
    )
    if done.returncode != 0:
        raise UnreadError(decoded.shown_text(done.stderr).strip())
    try:
        run = decoded.as_object(decoded.load_json(done.stdout), "gh's answer")
        status = decoded.as_str(run.get("status"), "status")
        ended = decoded.as_str(run.get("conclusion"), "conclusion")
    except decoded.UndecodableError as err:
        raise UnreadError(str(err)) from err
    return ended if status == "completed" else None


def wait(repo: str, tag: str, address: str) -> str:
    """Read the run at an address until it has ended.

    Returns:
        Its conclusion.

    Raises:
        findings.RefusedError: READS reads in a row failed.

    """
    failed: list[str] = []
    while len(failed) < READS:
        try:
            ended = conclusion(repo, address)
        except UnreadError as err:
            failed.append(str(err))
        else:
            if ended is not None:
                return ended
            failed.clear()
        time.sleep(INTERVAL)
    raise findings.RefusedError(
        f"{tag}: the rebuild could not be read to its end: {address}",
        failed,
        annotate=True,
    )


def main(argv: list[str]) -> int:
    """Rebuild the latest release at its own tag, and end as that run does.

    An input not set, a latest release that cannot be read, a run that
    does not start and one that cannot be read end it at the launcher.

    Returns:
        0: the run at the tag is green.

    Raises:
        findings.RefusedError: the run at the tag ended anything but green.

    """
    argparse.ArgumentParser(
        prog="belt repro-latest",
        description="Rebuild the latest release at its own tag, and end as that run",
    ).parse_args(argv)
    repo = inputs.required("GITHUB_REPOSITORY")
    file = workflow_file(inputs.required("GITHUB_WORKFLOW_REF"))
    tag = latest(repo)
    address = start(repo, file, tag)
    workflow_command.notice(f"{file} rebuilds {tag}: {address}")
    if wait(repo, tag, address) != "success":
        raise findings.RefusedError(
            f"{tag} did not rebuild to the published bytes by its own workflow:"
            f" {address}",
            annotate=True,
        )
    return 0
