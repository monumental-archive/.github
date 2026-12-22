"""audit_legs.py's pathspecs, on inputs nobody wrote down.

The properties of `tests/unit/test_audit_legs.py`'s fixed rows (#1548),
over generated paths and pathspecs:

- Invariance (V): a literal pathspec names exactly its own path and
  the paths below it, never a sibling that only shares its prefix; a
  path matches every glob made from it by turning segments into `*`,
  because a glob's `*` crosses `/`.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import given
from hypothesis import strategies as st

from belt import audit_legs


def named(segment: str) -> bool:
    """Tell whether a path segment names something, not `.` or `..`.

    Returns:
        True when it does.

    """
    return segment not in {".", ".."}


SEGMENT = st.from_regex(r"[a-z0-9_.-]{1,6}", fullmatch=True).filter(named)
PATH = st.lists(SEGMENT, min_size=1, max_size=4)


# git's default pathspec meaning.
@given(PATH, PATH, st.sampled_from(["", "/"]))
def test_a_literal_names_itself_and_below(
    base: list[str], below: list[str], slash: str
) -> None:
    """Itself and its descendants; a prefix sibling never."""
    pattern = "/".join(base) + slash
    path = "/".join(base)
    assert audit_legs.matches(pattern, path)
    assert audit_legs.matches(pattern, f"{path}/{'/'.join(below)}")
    assert not audit_legs.matches(pattern, f"{path}x")


@given(PATH, st.data())
def test_a_path_matches_its_globs(segments: list[str], data: st.DataObject) -> None:
    """Segments turned into `*`, or one leading `*` for directories."""
    parts = [s if not data.draw(st.booleans()) else "*" for s in segments]
    if len(parts) > 1 and data.draw(st.booleans()):
        parts = ["*", parts[-1]]
    if "*" not in parts:
        parts[0] = "*"
    assert audit_legs.matches("/".join(parts), "/".join(segments))
