"""repro_issue.py's wording, on any run the step can describe.

The properties of `test_repro_issue.py`'s fixed rows (#1556), over
generated tags, classes, manifests and compare-step outcomes:

- V: the finding names the comparison — a verdict, a differing digest,
  an escaped pin — exactly when the compare step's outcome is
  `failure`; every other outcome, whatever its spelling, says
  that no verdict was reached and names that outcome.
- V: a verdict's scope is the class's own artifacts exactly when the
  manifest handed on has anything but whitespace in it, and the whole
  release otherwise.
- V: the step writes exactly that finding and ends red; a tag, class or
  outcome not given is refused by name, and starts nothing.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import dataclasses

from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings
from belt.release import repro_issue as repro
from tests.support.answering import Answer, answering
from tests.support.ended import ended

TAG = st.from_regex(
    r"v[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}(-[a-z0-9.]{1,6})?", fullmatch=True
)
CLASS = st.from_regex(r"[a-z][a-z0-9-]{0,15}", fullmatch=True)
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


RUNS = st.builds(repro.Run, tag=TAG, cls=CLASS, manifest=MANIFEST, compare=COMPARE)


# V: a verdict is worded exactly when the comparison failed.
@given(RUNS)
@example(repro.Run("v1.0.0", "go-binary", "", "skipped"))
@example(repro.Run("v1.0.0", "go-binary", " \n", "failure"))
def test_verdict_exactly_on_failure(run: repro.Run) -> None:
    """The verdict words appear iff compare is `failure`."""
    message, detail = repro.finding(run)
    failed = run.compare == "failure"
    # The outcome is echoed as written; its own words are not a verdict.
    echoed = f"(the compare step was {run.compare})"
    said = "\n".join(detail)
    text = f"{message}\n{said.replace(echoed, '')}"
    for words in VERDICT:
        assert (words in text) == failed, (words, run)
    assert (message == "could not be compared") == (not failed)
    if not failed:
        assert "no verdict was reached" in said
        assert echoed in said


@given(RUNS)
def test_scope_follows_the_manifest(run: repro.Run) -> None:
    """Per-class scope iff the manifest is not blank."""
    failed = dataclasses.replace(run, compare="failure")
    _, detail = repro.finding(failed)
    scoped = f"Judged population: the {run.cls} artifacts {run.tag} published."
    assert (scoped in detail) == bool(run.manifest.strip()), run
    said = "\n".join(detail)
    assert ("carries no per-class typing" in said) == (not run.manifest.strip())


# What a variable of the environment can hold.
VALUE = st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=8)
STEP = st.fixed_dictionaries({
    "TAG": TAG | VALUE,
    "CLASS": CLASS | VALUE,
    "MANIFEST": VALUE,
    "COMPARE": st.sampled_from(["failure", "skipped", "cancelled"]) | VALUE,
})


# V: the step is red whatever it says, and says what `finding` words.
@given(STEP)
def test_the_step_writes_the_finding(env: dict[str, str]) -> None:
    """MANIFEST alone may be blank; any other left out is refused by name."""
    with answering(lambda _call: Answer(), **env) as tools:
        said = ended("repro-check", lambda: repro.main([]))
    assert not tools.calls
    assert said.status == 1
    missing = next((n for n in ("TAG", "CLASS", "COMPARE") if not env[n]), None)
    if missing:
        assert said.err == f"repro-check: {missing} must be set\n"
        return
    run = repro.Run(env["TAG"], env["CLASS"], env["MANIFEST"], env["COMPARE"])
    message, detail = repro.finding(run)
    wanted = findings.RefusedError(message, detail, subject=f"{run.tag} {run.cls}")
    wanted.task = "repro-check"
    assert said.err == f"{wanted.said()}\n"
