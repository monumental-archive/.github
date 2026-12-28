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

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import given
from hypothesis import strategies as st

from belt import plan_producers as pp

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
            *data.draw(st.sampled_from([[], ["# a workflow"]])),
            f"# plan-producer: {klass} {prefix}",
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
    st.lists(st.text(max_size=20).map("# {}".format), max_size=4),
)
def test_a_marker_states_no_class(
    klass: str, prefix: str, stated: list[str], prose: list[str]
) -> None:
    """The class counts where the rest of the leg names it, and only there."""
    marker = f"# plan-producer: {klass} {prefix}"
    alone = pp.Leg([], [], [*prose, marker], stated)
    named = any(klass in text for text in (*stated, *prose))
    assert pp.states(alone, klass) == named
    assert pp.states(pp.Leg([], [], [marker], [*stated, klass]), klass)
    assert pp.states(pp.Leg([], [], [marker, f"# {klass}"], stated), klass)
