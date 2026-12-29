"""repro_issue.py's wording, on any run the step can describe.

The properties of `test_repro_issue.py`'s fixed rows (#1556), over
generated tags, classes, manifests and compare-step outcomes:

- V: the issue names the comparison — a verdict, a differing digest,
  an escaped pin — exactly when the compare step's outcome is
  `failure`; every other outcome, whatever its spelling, files an
  issue that says no verdict was reached and names that outcome.
- V: a verdict's scope is the class's own artifacts exactly when the
  manifest handed on has anything but whitespace in it, and the whole
  release otherwise; the title carries the tag, the class and the run
  whichever way it went.
- V: the step files exactly that issue, once, and ends with gh's status;
  a run id, tag, class or outcome not given is refused and files none.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import dataclasses

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings
from belt.release import repro_issue as repro
from tests.support.answering import Answer, answering

TAG = st.from_regex(
    r"v[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}(-[a-z0-9.]{1,6})?", fullmatch=True
)
CLASS = st.from_regex(r"[a-z][a-z0-9-]{0,15}", fullmatch=True)
RUN_ID = st.integers(1, 10**12).map(str)
# Every outcome a step reports, and spellings near `failure`.
COMPARE = st.sampled_from([
    "failure",
    "success",
    "skipped",
    "cancelled",
    "",
    "Failure",
    " failure",
    "failure\n",
]) | st.text(max_size=10)
MANIFEST = st.text(max_size=20) | st.sampled_from(["", " ", "\n\t", '{"entries":[]}'])
VERDICT = (
    "did not rebuild to the published bytes",
    "escaped the pinning",
    "not a pass",
)


def run_of(drawn: tuple[str, str, str, str, str]) -> repro.Run:
    """Make one failed audit run of its drawn fields.

    Returns:
        The run.

    """
    run_id, tag, cls, manifest, compare = drawn
    return repro.Run(
        tag=tag,
        cls=cls,
        manifest=manifest,
        compare=compare,
        run_id=run_id,
        run_url=f"https://github.com/o/r/actions/runs/{run_id}",
    )


# One failed audit run.
RUNS = st.tuples(RUN_ID, TAG, CLASS, MANIFEST, COMPARE).map(run_of)


# V: a verdict is worded exactly when the comparison failed.
@given(RUNS)
@example(repro.Run("v1.0.0", "go-binary", "", "skipped", "7", "https://x/7"))
@example(repro.Run("v1.0.0", "go-binary", " \n", "failure", "7", "https://x/7"))
def test_verdict_exactly_on_failure(run: repro.Run) -> None:
    """The verdict words appear iff compare is `failure`."""
    title, body = repro.issue(run)
    failed = run.compare == "failure"
    # The outcome is echoed as written; its own words are not a verdict.
    echoed = f"(the compare step was {run.compare})"
    text = f"{title}\n{body.replace(echoed, '')}"
    for words in VERDICT:
        assert (words in text) == failed, (words, run)
    assert ("could not be compared" in title) == (not failed)
    if not failed:
        assert "no verdict was reached" in body
        assert f"(the compare step was {run.compare})" in body
    assert title.startswith(f"repro-check: {run.tag} {run.cls} "), title
    assert title.endswith(f"(run {run.run_id})"), title
    assert run.run_url in body


@given(RUNS)
def test_scope_follows_the_manifest(run: repro.Run) -> None:
    """Per-class scope iff the manifest is not blank."""
    failed = dataclasses.replace(run, compare="failure")
    _, body = repro.issue(failed)
    scoped = f"Judged population: the {run.cls} artifacts {run.tag} published."
    assert (scoped in body) == bool(run.manifest.strip()), run
    assert ("carries no per-class typing" in body) == (not run.manifest.strip())


# What a variable of the environment can hold.
VALUE = st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=8)
STEP = st.fixed_dictionaries({
    "TAG": TAG | VALUE,
    "CLASS": CLASS | VALUE,
    "MANIFEST": VALUE,
    "COMPARE": st.sampled_from(["failure", "skipped", "cancelled"]) | VALUE,
    "GITHUB_REPOSITORY": st.just("o/r"),
    "GITHUB_SERVER_URL": st.just("https://h"),
    "GITHUB_RUN_ID": RUN_ID,
})


# V: one issue, as worded, and gh's status is the step's.
@given(STEP, st.integers(0, 255))
def test_the_step_files_the_issue(env: dict[str, str], status: int) -> None:
    """Every input but MANIFEST is one the step cannot do without."""
    with answering(lambda _call: Answer(status), **env) as tools:
        if not (env["TAG"] and env["CLASS"] and env["COMPARE"]):
            with pytest.raises(findings.RefusedError, match="must be set"):
                repro.main([])
            assert not tools.calls
            return
        assert repro.main([]) == status
    run = repro.Run(
        tag=env["TAG"],
        cls=env["CLASS"],
        manifest=env["MANIFEST"],
        compare=env["COMPARE"],
        run_id=env["GITHUB_RUN_ID"],
        run_url=f"https://h/o/r/actions/runs/{env['GITHUB_RUN_ID']}",
    )
    (call,) = tools.calls
    assert call.argv[:3] == ["gh", "issue", "create"]
    assert (call.after("--title"), call.after("--body")) == repro.issue(run)
    assert call.after("--repo") == "o/r"
