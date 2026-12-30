"""from_digests.py's verdict, on trees nobody wrote down (#3658).

- Invariance (V): over the tracked Dockerfiles and the bases of each, the
  command is red exactly when a base has no digest, and names each one
  with its file, in order; with no Dockerfile it skips.
- Refusal (R): a tracked Dockerfile that is not in the tree ends 2, never
  a pass.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt import from_digests
from tests.support import trees
from tests.support.ended import ended

TASK = "lint:from-digests"
PINNED = ("rust:1@sha256:0f", "rust@sha256:0f")
LOOSE = ("rust:1", "rust", "rust@sha512:0f", "$BASE")
BASES = st.lists(st.sampled_from([*PINNED, *LOOSE]), max_size=3)


@given(
    st.dictionaries(
        st.sampled_from(["Dockerfile", "a/Dockerfile", "b.Dockerfile"]),
        st.none() | BASES,
    )
)
@example({})
@example({"Dockerfile": [PINNED[0]], "a/Dockerfile": None})
def test_red_exactly_on_a_base_without_its_digest(
    drawn: dict[str, list[str] | None],
) -> None:
    """Each named as `file(base)`."""
    files = {
        name: None if bases is None else "".join(f"FROM {base}\n" for base in bases)
        for name, bases in drawn.items()
    }
    with trees.standing(files):
        ran = ended(TASK, lambda: from_digests.main([]))
    loose = [
        f"{name}({base})"
        for name, bases in sorted(drawn.items())
        for base in bases or ()
        if base in LOOSE
    ]
    if not drawn:
        assert ran == (0, f"{TASK}: no Dockerfiles tracked, skipped\n", "")
    elif None in drawn.values():
        assert (ran.status, ran.out) == (2, "")
        assert "is not readable" in ran.err
    elif loose:
        assert (ran.status, ran.out) == (1, "")
        said = f"{TASK}: FROM without a digest pin: {' '.join(loose)}"
        assert ran.err.splitlines()[0] == said
    else:
        assert ran == (0, f"{TASK}: ok\n", "")
