"""repro_latest.py, on any release, caller and answer of `gh`'s.

The properties of `test_repro_latest.py`'s fixed rows (#3855), over
generated tags, workflow refs and answers, each taken from outside:

- V: exactly one workflow is started, the file the ref names at the
  latest release's tag, wherever that tag is a v* release's, and none
  where it is not.
- V: the run read is the one `gh` named, and none where it named none or
  refused; it is read until it is completed, or five reads in a row fail.
- V: the step is green exactly when that run's conclusion is `success`;
  anything else is one finding that names the tag, with `gh`'s words where
  it gave no answer and the run's address where there is one, and it says
  the bytes did not rebuild only where the run itself said how it ended.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import re
from types import SimpleNamespace

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt.release import repro_latest
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

REPO = "o/r"
ADDRESS = f"https://github.com/{REPO}/actions/runs/7"
TAG = st.from_regex(r"v[0-9]{1,2}\.[0-9](-[a-z.@]{1,4})?", fullmatch=True)
# Any text the forge can answer on one line.
LINE = st.text(
    st.characters(codec="utf-8", exclude_categories=["Cc", "Zl", "Zp"]), max_size=6
)
FILE = st.from_regex(r"[A-Za-z0-9_@. -]{1,8}\.ya?ml", fullmatch=True)
# A ref may hold what a file's name does, `@` and `/` too.
REF = st.from_regex(r"refs/(heads|tags)/[a-z@./-]{1,10}", fullmatch=True)
REFUSED = st.builds(
    Answer,
    st.integers(1, 255),
    err=st.binary(max_size=12) | st.just(b"HTTP 422: no\n"),
)


# What `gh` prints of a run it started, among lines it might add.
RUN = st.integers(1, 10**12).map(
    lambda number: f"https://github.com/{REPO}/actions/runs/{number}"
)
STARTED = st.builds(
    lambda before, run: Answer(out=f"{before}{run}\n".encode()),
    st.sampled_from(["", "started\n"]),
    RUN | LINE,
)
NAMED = Answer(out=f"{ADDRESS}\n".encode())


RUNNING = Answer(out=b'{"conclusion":"","status":"in_progress"}')
BROKEN = Answer(1, err=b"HTTP 502\n")
ENDS = st.sampled_from(["success", "success", "failure", "cancelled", ""]) | LINE


def completed(conclusion: str) -> Answer:
    """Print a run that has ended.

    Returns:
        What `gh` answers of it.

    """
    run = {"status": "completed", "conclusion": conclusion}
    return Answer(out=json.dumps(run).encode())


def taken(reads: list[Answer]) -> tuple[int, bool]:
    """Count the reads made before the run's end, and say if they gave up.

    `reads` are the answers before the one that says the run has ended.

    Returns:
        How many of them are made, and whether the last five all failed.

    """
    for at in range(5, len(reads) + 1):
        if all(read.status for read in reads[at - 5 : at]):
            return at, True
    return len(reads), False


@given(
    TAG | LINE,
    st.tuples(FILE, REF),
    STARTED | REFUSED,
    st.lists(st.sampled_from([RUNNING, BROKEN, BROKEN, BROKEN]) | REFUSED, max_size=9),
    ENDS,
)
@example("v1.0", ("a@b.yml", "refs/heads/x@refs/y"), NAMED, [], "success")
@example("v1.0", ("a.yml", "refs/heads/main"), NAMED, [BROKEN] * 4, "success")
@example(
    "v1.0", ("a.yml", "refs/heads/main"), NAMED, [RUNNING, *[BROKEN] * 5], "failure"
)
@example("v1.0", ("a.yml", "refs/heads/main"), Answer(out=b"\n"), [], "success")
@example("v0.0", ("0.yml", "refs/heads/@"), Answer(1, err=b"\0\n\0"), [], "success")
def test_the_step_ends_as_the_run_it_started(
    tag: str,
    caller: tuple[str, str],
    started: Answer,
    reads: list[Answer],
    conclusion: str,
) -> None:
    """One start at the release's own tag, or none; red unless its run is green."""
    file, ref = caller
    latest = Answer(out=f"HTTP/2.0 200 OK\r\n\r\n{tag}\n".encode())
    answers = {"api": iter([latest]), "workflow": iter([started])}
    answers["run"] = iter([*reads, completed(conclusion)])

    def answer(call: Call) -> Answer:
        return next(answers[call.argv[1]])

    with (
        pytest.MonkeyPatch.context() as patched,
        answering(
            answer,
            GITHUB_REPOSITORY=REPO,
            GITHUB_WORKFLOW_REF=f"{REPO}/.github/workflows/{file}@{ref}",
        ) as tools,
    ):
        patched.setattr(repro_latest, "time", SimpleNamespace(sleep=lambda _: None))
        said = ended("repro-latest", lambda: repro_latest.main([]))
    after = [call.argv for call in tools.calls][1:]
    if not re.fullmatch(r"v[0-9]\S*", tag):
        assert (said.status, after) == (1, [])
        assert "is not a v* release" in said.err
        return
    assert after[0] == ["gh", "workflow", "run", file, "--repo", REPO, "--ref", tag]
    named = [] if started.status else re.findall(rb"/runs/(\d+)\n", started.out)
    made, gave_up = taken(reads)
    want = [run.decode() for run in named] * (made + (not gave_up))
    assert [read[3] for read in after[1:]] == want
    finding = verdict(tag, started, reads, conclusion)
    if finding is None:
        assert (said.status, said.err) == (0, "")
        return
    lines = [f"::error::repro-latest: {finding}", *(f"  {x}" for x in finding.detail)]
    assert (said.status, said.err) == (1, "".join(f"{line}\n" for line in lines))


def verdict(
    tag: str, started: Answer, reads: list[Answer], conclusion: str
) -> findings.RefusedError | None:
    """Word how a release's rebuild ended, from `gh`'s answers.

    Returns:
        The finding; None for a green run.

    """
    if started.status:
        words = decoded.shown_text(started.err).strip()
        return findings.RefusedError(
            f"{tag} cannot be rebuilt by its own workflow: {words}"
        )
    address = started.out.decode().split("\n")[-2]
    if not address.startswith("https://"):
        return findings.RefusedError(f"{tag}: gh started the rebuild and named no run")
    made, gave_up = taken(reads)
    if gave_up:
        said = [decoded.shown_text(r.err).strip() for r in reads[made - 5 : made]]
        return findings.RefusedError(
            f"{tag}: the rebuild could not be read to its end: {address}", said
        )
    if conclusion == "success":
        return None
    return findings.RefusedError(
        f"{tag} did not rebuild to the published bytes by its own workflow: {address}"
    )
