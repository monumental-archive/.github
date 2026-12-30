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

A WATCH THAT BREAKS IS NO VERDICT. `gh run watch` ends 1 for a run that
is not green and says nothing of it on standard error; it ends 1 too
where a read of the forge failed, and says why there. The second is said
as itself, so a forge that did not answer never reads as bytes that
differ.

stdlib only.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import PurePosixPath

from belt import decoded, findings, inputs, pinned, typed_std, workflow_command
from belt.release import forge, repro_resolve

# The address of the run `gh workflow run` started, on a line of its own.
RUN = re.compile(r"^https://\S+/actions/runs/([0-9]+)$", re.MULTILINE | re.ASCII)

# The seconds between two reads of the run. A rebuild takes minutes, and
# `gh`'s own 3 would read the forge some hundreds of times in each.
INTERVAL = 30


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


def start(repo: str, file: str, tag: str) -> re.Match[str]:
    """Start a workflow at a tag.

    Returns:
        The address of the run `gh` says it started, its id the group.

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
    run = RUN.search(decoded.shown_text(done.stdout))
    if run is None:
        raise findings.RefusedError(
            f"{tag}: gh started the rebuild and named no run", annotate=True
        )
    return run


def watch(repo: str, tag: str, run: re.Match[str]) -> None:
    """Wait for the run at a tag to end, its jobs shown as they go.

    Raises:
        findings.RefusedError: it ended anything but green, or `gh` could
            not watch it to its end.

    """
    done = subprocess.run(
        [
            pinned.tool("gh"),
            "run",
            "watch",
            typed_std.required(run, 1),
            "--repo",
            repo,
            "--exit-status",
            "--interval",
            str(INTERVAL),
        ],
        stderr=subprocess.PIPE,
    )
    if done.returncode == 0:
        return
    if words := decoded.shown_text(done.stderr).strip():
        raise findings.RefusedError(
            f"{tag}: the rebuild could not be watched to its end: {run[0]}",
            [words],
            annotate=True,
        )
    raise findings.RefusedError(
        f"{tag} did not rebuild to the published bytes by its own workflow: {run[0]}",
        annotate=True,
    )


def main(argv: list[str]) -> int:
    """Rebuild the latest release at its own tag, and end as that run does.

    An input not set, a latest release that cannot be read, a run that
    does not start and one that is not green end it at the launcher.

    Returns:
        0: the run at the tag is green.

    """
    argparse.ArgumentParser(
        prog="belt repro-latest",
        description="Rebuild the latest release at its own tag, and end as that run",
    ).parse_args(argv)
    repo = inputs.required("GITHUB_REPOSITORY")
    file = workflow_file(inputs.required("GITHUB_WORKFLOW_REF"))
    tag = latest(repo)
    run = start(repo, file, tag)
    workflow_command.notice(f"{file} rebuilds {tag}: {run[0]}")
    watch(repo, tag, run)
    return 0
