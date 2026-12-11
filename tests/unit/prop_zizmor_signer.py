"""zizmor_signer.py's exemption, on findings nobody wrote down.

The properties of `test_zizmor_signer.py`'s fixed rows (#1548), over
generated zizmor findings:

- Invariance (V): a finding is dropped exactly when its audit is
  exempt and every reference it carries, in the location kind that
  audit uses, is in the signer's repository, however the owner and
  repository are cased; the order of the findings never changes how
  many are dropped or kept.
- Refusal (R): whatever zizmor writes to stdout, the audit, ended as
  the launcher ends it, answers 0, zizmor's status, or its own refusal
  1, and never a traceback (#1555: a finding whose ident, locations or
  location fields were the wrong type raised). A finding drawn whole
  is recorded when it is kept, so the run is zizmor's 14; one of any
  other shape is refused: 1.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import io
import json

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import launcher
from belt import zizmor_signer as zs
from tests.unit.test_zizmor_signer import answers

SIGNER = "Org/Signer"
WORKFLOW = f"{SIGNER}/.github/workflows/sign.yml"
REPO = st.sampled_from([
    "Org/Signer",
    "org/signer",
    "ORG/SIGNER",
    "org/other",
    "else/signer",
])
SHA = st.from_regex(r"[0-9a-f]{40}", fullmatch=True)
IDENT = st.sampled_from([*zs.AUDITS, "unpinned-uses", "excessive-permissions"])


Drawn = tuple[dict[str, object], bool]


def location(kind: str, feature: str) -> dict[str, object]:
    """Write one location whole, as zizmor does.

    Returns:
        The location, of that kind, covering that source.

    """
    return {
        "symbolic": {
            "key": {"Local": {"verbatim_path": ".github/workflows/x.yml"}},
            "annotation": "this step",
            "kind": kind,
        },
        "concrete": {"location": {"start_point": {"row": 0}}, "feature": feature},
    }


def draw_finding(draw: st.DrawFn) -> Drawn:
    """Draw a finding and whether it is on the signer.

    Returns:
        The finding and the verdict its construction implies.

    """
    ident = draw(IDENT)
    kind = zs.AUDITS[ident][0] if ident in zs.AUDITS else "Primary"
    repos = draw(st.lists(REPO, min_size=1, max_size=3))
    locations: list[dict[str, object]] = []
    for repo in repos:
        ref = f"{repo}/.github/workflows/x.yml@{draw(SHA)}"
        feature = draw(
            st.sampled_from([ref, f"- uses: {ref} # main", f"uses: '{ref}'"])
        )
        locations.append(location(kind, feature))
    # Every finding has a Primary location; another kind is context.
    if kind != "Primary" or draw(st.booleans()):
        other = "Hidden" if kind == "Primary" else "Primary"
        locations.append(location(other, "else/where@main"))
    on = ident in zs.AUDITS and all(r.lower() == SIGNER.lower() for r in repos)
    found: dict[str, object] = {
        "ident": ident,
        "desc": "a finding",
        "determinations": {"severity": "Low"},
        "locations": locations,
    }
    return found, on


finding = st.composite(draw_finding)


# Dropped exactly when every reference is the signer's.
@given(finding())
def test_on_signer_exactly_when_every_reference_is(drawn: Drawn) -> None:
    """Case of owner and repository does not matter."""
    found, on = drawn
    signer = zs.signer_repository(WORKFLOW)
    read = zs.finding(found, "findings[0]")
    assert read is not None
    assert read.on_signer(signer) == on, found


@given(st.data(), st.lists(finding(), max_size=6))
def test_order_does_not_matter(data: st.DataObject, drawn: list[Drawn]) -> None:
    """The same findings in any order: same status, same counts."""
    findings = [f for f, _ in drawn]
    shuffled = data.draw(st.permutations(findings))
    results: list[tuple[int, str]] = []
    for each in (findings, shuffled):
        out = io.StringIO()
        ran = zs.Ran(14, json.dumps(each).encode(), b"")
        with (
            pytest.MonkeyPatch.context() as patched,
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            patched.setattr(zs, "run_zizmor", answers(ran))
            for name, value in ENV.items():
                patched.setenv(name, value)
            status = zs.audited(zs.signer_repository(WORKFLOW), [])
        results.append((status, out.getvalue()))
    assert results[0] == results[1]
    assert results[0][0] == (0 if all(on for _, on in drawn) else 14)


# The leg's environment, a token present and no findings file.
ENV = {"GH_TOKEN": "a token", "MISE_TASK_NAME": "audit:actions", "ORG_FINDINGS": ""}


SCALAR: st.SearchStrategy[object] = (
    st.none() | st.booleans() | st.integers() | st.text(max_size=10)
)


def nested(inner: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Wrap values in an array or an object.

    Returns:
        The strategy one level deeper.

    """
    arrays: st.SearchStrategy[object] = st.lists(inner, max_size=4)
    objects: st.SearchStrategy[object] = st.dictionaries(
        st.text(max_size=10), inner, max_size=4
    )
    return arrays | objects


def dumped(value: object) -> str:
    """Serialise a value as JSON.

    Returns:
        The document.

    """
    return json.dumps(value)


JSON: st.SearchStrategy[object] = st.recursive(SCALAR, nested, max_leaves=15)
SYMBOLIC: st.SearchStrategy[object] = st.one_of(
    JSON, st.fixed_dictionaries({"kind": JSON})
)
CONCRETE: st.SearchStrategy[object] = st.one_of(
    JSON, st.fixed_dictionaries({"feature": JSON})
)
LOCATION: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {}, optional={"symbolic": SYMBOLIC, "concrete": CONCRETE}
)
LOCATIONS: st.SearchStrategy[object] = st.one_of(JSON, st.lists(LOCATION, max_size=3))
ANY_IDENT: st.SearchStrategy[object] = st.one_of(IDENT, JSON)
SHAPED: st.SearchStrategy[list[dict[str, object]]] = st.lists(
    st.fixed_dictionaries(
        {"ident": ANY_IDENT}, optional={"locations": LOCATIONS, "ignored": JSON}
    ),
    max_size=3,
)


# Any output of zizmor is answered, never a traceback.
@given(st.one_of(JSON.map(dumped), SHAPED.map(dumped), st.text(max_size=40)))
@example('[{"ident": "stale-action-refs", "locations": [{"symbolic": "x"}]}]')
@example('[{"ident": []}]')
def test_main_answers_any_output(stdout: str) -> None:
    """0, 1 or 14."""
    ran = zs.Ran(14, stdout.encode(), b"")
    with (
        pytest.MonkeyPatch.context() as patched,
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        patched.setattr(zs, "run_zizmor", answers(ran))
        for name, value in ENV.items():
            patched.setenv(name, value)
        status = launcher.ended(lambda: zs.audited(zs.signer_repository(WORKFLOW), []))
    assert status in {0, 1, 14}
