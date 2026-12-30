"""Name the run whose example database a Python search starts from (#3808).

    belt kept-examples

The `python-fuzz` job of repo-deep-tests.yml keeps Hypothesis's example
database from one run to the next as an artifact under NAME, Hypothesis's
own name for it. This reads GitHub's listing of the artifacts of that
name and writes `run=<id>` for the step after it, the pinned
`actions/download-artifact`, which takes a run's artifact by its id.

The run is that of the newest artifact that has not expired and that a
run on the repository's own default branch kept. A run on any other
branch reads that one too, and what it uploads is read by none. A fork
can name a branch as this repository names its default one, so the
branch counts only where the run's head is this repository's.

Where there is none, `run=` is empty, the step after is skipped, and the
search starts from nothing, which this says. A listing that cannot be
read is red and never read as none: that search would start again from
nothing, and what it kept would stand in for all the runs before it.

Reads GITHUB_REPOSITORY, DEFAULT_BRANCH and GITHUB_OUTPUT, and GH_TOKEN
through `gh`: the job's own token, with `actions: read`.
"""

import argparse
from pathlib import Path

from belt import decoded, findings, inputs, workflow_command
from belt.release import forge

NAME = "hypothesis-example-db"


def newest(pages: object, branch: str) -> int | None:
    """Name the run that kept the newest database the search may start from.

    `pages` are the artifacts listing's, and `branch` the default one. An
    artifact, or a part of one, not in GitHub's shape is the reader's
    refusal, but for one with no run, which no branch kept.

    Returns:
        The run's id; None where no artifact may be read.

    """
    kept: list[tuple[str, int]] = []
    for page in decoded.as_array(pages, "the pages"):
        listed = decoded.as_object(page, "a page").get("artifacts")
        for entry in decoded.as_array(listed, "a page's artifacts"):
            artifact = decoded.as_object(entry, "an artifact")
            run = artifact.get("workflow_run")
            if (
                artifact.get("expired") is False
                and decoded.is_object(run)
                and run.get("head_branch") == branch
                and run.get("head_repository_id") == run.get("repository_id")
            ):
                made = decoded.as_str(artifact.get("created_at"), "created_at")
                kept.append((made, decoded.as_int(run.get("id"), "a run's id")))
    return max(kept)[1] if kept else None


def listing(repo: str) -> object:
    """Read every page of the repository's artifacts of the name.

    Returns:
        The pages.

    Raises:
        findings.RefusedError: gh failed, its own words above.

    """
    endpoint = f"repos/{repo}/actions/artifacts?name={NAME}&per_page=100"
    done = forge.gh("api", endpoint, "--paginate", "--slurp")
    if done.returncode != 0:
        raise findings.RefusedError(
            f"could not list the artifacts named {NAME} (gh exit {done.returncode})"
        )
    return decoded.load_json(done.stdout)


def main(argv: list[str]) -> int:
    """Write the run to restore from as the step's `run` output.

    Returns:
        0; a listing that cannot be read is a refusal.

    """
    parser = argparse.ArgumentParser(
        prog="belt kept-examples", description=__doc__.splitlines()[0]
    )
    parser.parse_args(argv)
    branch = inputs.required("DEFAULT_BRANCH")
    output = Path(inputs.required("GITHUB_OUTPUT"))
    run = newest(listing(inputs.required("GITHUB_REPOSITORY")), branch)
    if run is None:
        workflow_command.say(
            f"kept-examples: no run on {branch} has kept a database:"
            " the search starts from nothing"
        )
    else:
        workflow_command.say(f"kept-examples: the search starts from run {run}'s")
    workflow_command.assign(output, {"run": "" if run is None else str(run)})
    return 0
