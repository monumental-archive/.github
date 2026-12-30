"""Say what a failed reproducibility audit found, as a finding.

`repro-check.yml`'s "Say what the audit found" step calls this as its one
command (#1386), where the job that compares has failed. The finding is
what the job's red-check issue lists (belt/standing_issue.py): the
workflow's `report` job opens that issue, adds to it while the audit
stays red and closes it when the audit is green (#3563).

INPUTS. From the environment, as the step sets them: `TAG`, `CLASS`,
`MANIFEST` (the typed manifest resolve handed on, or empty) and
`COMPARE` (the compare step's outcome).

WHICH STEP FAILED DECIDES WHAT THE FINDING MAY SAY (#1262). The step
runs on `failure()`, which is true for ANY failed step in the job, and a
mise download that died five times on curl exit 22 filed release-lab#305
as a pinning defect against a release whose bytes matched. Only a
comparison that ran and failed is a verdict; anything else (skipped,
cancelled) is no verdict, and is still said, because an audit that
could not judge must be seen.

A VERDICT NAMES ITS SCOPE. One run rebuilds ONE class, so a finding
belongs to that class and to the population the verdict judged. The old
wording asserted "a build input has escaped the pinning" over the whole
release, which is how release-lab#226 and #227 were filed twice, under
identical titles, against a release that was fine. The subject carries
the class for the same reason. The scope sentence reads the SAME input
that chose the document the verdict judged, so the two cannot disagree.

A DIFFERENCE IS NEVER A NEWER CANON'S (#3855). The audit runs at the
release's own tag, so the workflow that rebuilds a release is the one
that built it. What is left is a build input nothing pinned, the
runner's image among them.

THE FINDING NAMES NO RUN. Its subject and message are what the report
knows it by from run to run, so one release, class and verdict is one
finding, still red the next week, where a run number made it a new one
(release-lab#445, #456). The issue links the run.

stdlib only.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass

from belt import findings, inputs

EXIT_RED = 1


@dataclass(frozen=True)
class Run:
    """One failed audit run, as the step describes it."""

    tag: str
    cls: str
    manifest: str
    compare: str


def finding(run: Run) -> tuple[str, list[str]]:
    """Word the finding for one failed run.

    Returns:
        The message and the detail, a sentence a line.

    """
    tag, cls, compare = run.tag, run.cls, run.compare
    if compare != "failure":
        return "could not be compared", [
            (
                f"The reproducibility audit set out to rebuild {tag} with the {cls}"
                " class workflow, and no verdict was reached: the job failed before"
                f" the comparison ran (the compare step was {compare})."
            ),
            "Nothing is known about the published bytes from this run.",
            f"Read the run to see which step failed, then start it again at {tag}.",
        ]
    if run.manifest.strip():
        scope = f"the {cls} artifacts {tag} published"
    else:
        scope = (
            f"every build subject {tag} published — it carries no per-class"
            f" typing, so this {cls} rebuild could not be scoped to its own class"
        )
    return "did not rebuild to the published bytes", [
        (
            f"The reproducibility audit rebuilt {tag} with the {cls} class workflow"
            " and the verdict is not a pass."
        ),
        f"Judged population: {scope}.",
        (
            "A digest that DIFFERS from the published one means a build input"
            " escaped the pinning, or a later runner image, which nothing pins,"
            " changed the bytes: the workflow that rebuilt it is the release's own."
        ),
        (
            "An artifact reported ABSENT is one in the judged population this"
            " rebuild did not produce; read the scope the run states before"
            " treating it as a pinning defect."
        ),
    ]


def main(argv: list[str]) -> int:
    """Write the finding.

    An input not set ends it at the launcher (the reader's refusal).

    Returns:
        EXIT_RED: the audit it speaks of failed.

    """
    argparse.ArgumentParser(
        prog="belt repro-issue", description="Say what a failed audit found"
    ).parse_args(argv)
    run = Run(
        tag=inputs.required("TAG"),
        cls=inputs.required("CLASS"),
        manifest=inputs.stated("MANIFEST"),
        compare=inputs.required("COMPARE"),
    )
    message, detail = finding(run)
    findings.finding(f"{run.tag} {run.cls}", message, detail)
    return EXIT_RED
