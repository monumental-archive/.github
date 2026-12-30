"""repro_latest.py, on any release, caller and answer of `gh`'s.

The properties of `test_repro_latest.py`'s fixed rows (#3855), over
generated tags, workflow refs and answers, each taken from outside:

- V: exactly one workflow is started, the file the ref names at the
  latest release's tag, wherever that tag is a v* release's, and none
  where it is not.
- V: the run watched is the one `gh` named, and none where it named none
  or refused.
- V: the step is green exactly when that run was; anything else is one
  finding that names the tag, with `gh`'s words where it refused and the
  run's address where there is one, and it says the bytes did not rebuild
  only where `gh` ended the watch without a complaint of its own.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, workflow_command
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


def verdict(tag: str, started: Answer, watched: Answer) -> list[str]:
    """Word how a release's rebuild ended, from `gh`'s two answers.

    Returns:
        The finding's message, then its detail; nothing for a green run.

    """
    if started.status:
        words = decoded.shown_text(started.err).strip()
        return [f"{tag} cannot be rebuilt by its own workflow: {words}"]
    address = started.out.decode().split("\n")[-2]
    if not address.startswith("https://"):
        return [f"{tag}: gh started the rebuild and named no run"]
    if not watched.status:
        return []
    if words := decoded.shown_text(watched.err).strip():
        return [
            f"{tag}: the rebuild could not be watched to its end: {address}",
            words,
        ]
    return [
        f"{tag} did not rebuild to the published bytes by its own workflow: {address}"
    ]


@given(
    TAG | LINE,
    st.tuples(FILE, REF),
    STARTED | REFUSED,
    st.just(Answer()) | st.just(Answer(1)) | REFUSED,
)
@example("v1.0", ("a@b.yml", "refs/heads/x@refs/y"), NAMED, Answer())
@example("v1.0", ("a.yml", "refs/heads/main"), NAMED, Answer(1))
@example("v1.0", ("a.yml", "refs/heads/main"), Answer(out=b"\n"), Answer())
@example("v1.0", ("a.yml", "refs/heads/main"), NAMED, Answer(1, err=b"\xff"))
def test_the_step_ends_as_the_run_it_started(
    tag: str, caller: tuple[str, str], started: Answer, watched: Answer
) -> None:
    """One start at the release's own tag, or none; red unless its run is green."""
    file, ref = caller
    latest = Answer(out=f"HTTP/2.0 200 OK\r\n\r\n{tag}\n".encode())
    answers = {"api": latest, "workflow": started, "run": watched}

    def answer(call: Call) -> Answer:
        return answers[call.argv[1]]

    with answering(
        answer,
        GITHUB_REPOSITORY=REPO,
        GITHUB_WORKFLOW_REF=f"{REPO}/.github/workflows/{file}@{ref}",
    ) as tools:
        said = ended("repro-latest", lambda: repro_latest.main([]))
    after = [call.argv for call in tools.calls][1:]
    if not re.fullmatch(r"v[0-9]\S*", tag):
        assert (said.status, after) == (1, [])
        assert "is not a v* release" in said.err
        return
    assert after[0] == ["gh", "workflow", "run", file, "--repo", REPO, "--ref", tag]
    named = [] if started.status else re.findall(rb"/runs/(\d+)\n", started.out)
    assert [watch[3] for watch in after[1:]] == [run.decode() for run in named]
    message, *detail = verdict(tag, started, watched) or [""]
    if not message:
        assert (said.status, said.err) == (0, "")
        return
    wanted = findings.RefusedError(message, detail)
    wanted.task = "repro-latest"
    head, *rest = wanted.said().split("\n")
    command = workflow_command.render("error", head)
    assert (said.status, said.err) == (1, "\n".join([command, *rest]) + "\n")
