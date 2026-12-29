"""plan_producers.py's join, on policies and workflows nobody wrote down.

The properties of `test_plan_producers.py`'s fixed rows (#1548), over
generated planned obligations and the legs that produce them, each as
`leg` reads a workflow:

- Invariance (V): a marker is never its own evidence: a leg states a
  class only where something other than a marker names it.
- Invariance (V): with every obligation produced (a marker beside the
  class name, and a prefix the file emits under) the join is clean;
  taking one producer away is a finding naming exactly that
  obligation, in whichever file and order the workflows come.

- T: a workflow's leg holds its steps, its commands, its lines of comment
  and every other word of it, however it is written.
- R: a policy that is any JSON document, and a workflow of any shape, are
  joined or refused by name, all that do not read together.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, stele_findings, workflow_yaml
from belt import plan_producers as pp
from tests.support import prop_workflows as drawn
from tests.support import trees
from tests.support.ended import ended
from tests.support.lost_comments import refusal
from tests.support.prop_damaged import broken
from tests.support.prop_json import JSON

CLASS = st.from_regex(r"[a-z]{3,6}-[a-z]{3,6}", fullmatch=True)
PREFIX = st.from_regex(r"sbom-[a-z]{2,6}-", fullmatch=True)


def draw_obligations(draw: st.DrawFn) -> list[tuple[str, str]]:
    """Draw planned (class, prefix) pairs, one prefix each.

    Returns:
        The pairs.

    """
    classes = draw(st.lists(CLASS, unique=True, min_size=1, max_size=4))
    prefixes = draw(
        st.lists(PREFIX, unique=True, min_size=len(classes), max_size=len(classes))
    )
    return list(zip(classes, prefixes, strict=True))


obligations = st.composite(draw_obligations)


def policy(pairs: list[tuple[str, str]]) -> pp.Policy:
    """Write the policy declaring the pairs as planned.

    Returns:
        The decoded policy.

    """
    return pp.read_policy({
        "evidence": {
            "classes": {
                klass: {"assetPrefixes": [{"prefix": prefix, "planned": True}]}
                for klass, prefix in pairs
            }
        }
    })


def producer(data: st.DataObject, klass: str, prefix: str) -> pp.Leg:
    """Build one leg that produces an obligation.

    Returns:
        The leg.

    """
    upload: dict[str, object] = {"with": {"name": f"sbom-plan-{klass}"}}
    as_env = data.draw(st.booleans())
    return pp.Leg(
        steps=[{"env": {"PLAN_DOC_PREFIX": prefix}}, upload] if as_env else [upload],
        commands=[] if as_env else [f"jq -n '{{doc: (\"{prefix}\" + $v)}}'"],
        comments=[
            *data.draw(st.sampled_from([[], ["a workflow"]])),
            f"plan-producer: {klass} {prefix}",
        ],
        stated=[f"build {klass}"],
    )


# Every obligation produced, or each missing one named.
@given(st.data(), obligations())
def test_clean_then_one_missing(
    data: st.DataObject, pairs: list[tuple[str, str]]
) -> None:
    """Clean with all producers; one finding per producer removed."""
    files = {f"w{i}.yml": producer(data, k, p) for i, (k, p) in enumerate(pairs)}
    order = data.draw(st.permutations(sorted(files)))
    files = {name: files[name] for name in order}
    assert pp.judge(policy(pairs), files) == []
    gone = data.draw(st.integers(0, len(pairs) - 1))
    del files[f"w{gone}.yml"]
    found = pp.judge(policy(pairs), files)
    klass, prefix = pairs[gone]
    assert len(found) == 1, found
    assert f"class {klass!r} declares the planned obligation {prefix!r}" in found[0]


# A marker cannot be its own evidence.
@given(
    CLASS,
    PREFIX,
    st.lists(st.text(max_size=20), max_size=4),
    st.lists(st.text(max_size=20).map("prose {}".format), max_size=4),
)
def test_a_marker_states_no_class(
    klass: str, prefix: str, stated: list[str], prose: list[str]
) -> None:
    """The class counts where the rest of the leg names it, and only there."""
    marker = f"plan-producer: {klass} {prefix}"
    alone = pp.Leg([], [], [*prose, marker], stated)
    named = any(klass in text for text in (*stated, *prose))
    assert pp.states(alone, klass) == named
    assert pp.states(pp.Leg([], [], [marker], [*stated, klass]), klass)
    assert pp.states(pp.Leg([], [], [marker, klass], stated), klass)


MARKERS = st.sampled_from(["plan-producer: a sbom-a-", "plan-producer: a", "why"])


@given(drawn.workflows(comments=MARKERS))
def test_a_leg_is_all_the_file_says(workflow: drawn.Workflow) -> None:
    """A line of comment is one of `comments`; every other word is stated."""
    with workflow.planted() as path:
        if why := refusal(workflow):
            with pytest.raises(decoded.UndecodableError) as refused:
                pp.leg(path)
            assert str(refused.value) == why
            return
        leg = pp.leg(path)
    jobs = workflow_yaml.jobs(workflow.document).values()
    assert leg.steps == [step for job in jobs for step in workflow_yaml.steps(job)]
    written_out = [run.text for run in workflow.runs if run.text.strip()]
    assert leg.commands == written_out
    whole = [remark.text for remark in workflow.remarks if remark.whole]
    ending = [remark.text for remark in workflow.remarks if not remark.whole]
    assert leg.comments == whole
    assert leg.stated == [*(scalar.text for scalar in workflow.scalars), *ending]


def of_policy(rows: object) -> object:
    """Put a class's `assetPrefixes` in a policy.

    Returns:
        The policy.

    """
    return {"evidence": {"classes": {"a": {"assetPrefixes": rows}}}}


ROW = st.fixed_dictionaries(
    {}, optional={"prefix": st.just("sbom-a-") | JSON, "planned": st.booleans() | JSON}
)
POLICY = st.one_of(
    JSON,
    JSON.map(of_policy),
    st.lists(ROW, max_size=2).map(of_policy),
    st.fixed_dictionaries({"evidence": JSON}),
).map(json.dumps)
LEG = ".github/workflows/build-a.yml"


@given(
    POLICY | st.just("{"),
    st.sampled_from([None, None, "on: [push\n"])
    | drawn.DOCUMENT.flatmap(broken).map(json.dumps),
)
def test_any_policy_and_shape_are_joined_or_refused(
    policy: str, leg: str | None
) -> None:
    """Never a traceback, and a refusal names a file or the join."""
    files: dict[str, str | bytes] = {stele_findings.POLICY: policy}
    if leg is not None:
        files[LEG] = leg
    with trees.standing(files):
        said = ended("lint:plan-producers", lambda: pp.main([]))
    if policy == "{":
        assert f"{stele_findings.POLICY}: does not read as JSON" in said.err
    if leg == "on: [push\n":
        assert f"{LEG}: does not read" in said.err
    if said.status:
        assert said.status == 1
        assert any(
            name in said.err
            for name in (stele_findings.POLICY, LEG, "the planned obligations and")
        )
    else:
        assert said.err == ""


@given(st.data(), obligations())
def test_the_tracked_files_are_joined(
    data: st.DataObject, pairs: list[tuple[str, str]]
) -> None:
    """Each producer a workflow of its own: clean, and red with one gone."""
    classes = {
        klass: {"assetPrefixes": [{"prefix": prefix, "planned": True}]}
        for klass, prefix in pairs
    }
    legs = {
        f".github/workflows/build-{klass}.yml": (
            f"jobs:\n  a:\n    # plan-producer: {klass} {prefix}\n"
            f"    name: build {klass}\n    steps:\n      - run: x\n"
            f"        env:\n          PLAN_DOC_PREFIX: {prefix}\n"
        )
        for klass, prefix in pairs
    }
    gone = data.draw(st.none() | st.sampled_from(pairs))
    if gone:
        del legs[f".github/workflows/build-{gone[0]}.yml"]
    held = json.dumps({"evidence": {"classes": classes}})
    with trees.standing({stele_findings.POLICY: held, **legs}):
        said = ended("lint:plan-producers", lambda: pp.main([]))
    if gone:
        assert said.status == 1
        assert f"class '{gone[0]}' declares the planned obligation" in said.err
    else:
        assert (said.status, said.err) == (0, "")
        assert f"{len(pairs)} planned obligation(s) joined" in said.out
