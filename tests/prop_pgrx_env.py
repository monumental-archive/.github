"""pgrx_env.py's default major, on cargo metadata nobody wrote.

The property of `test_pgrx_env.py`'s fixed default-major rows (#1555),
over generated `default` features:

- Invariance (V): a crate's default major is its one `pgNN` default
  feature, in any order among the others, and nothing when it names
  none or several.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import strategies as st

from belt import pgrx_env as pe
from belt.testing.typed_hypothesis import given


# One pgNN in default, or nothing.
@given(
    st.data(),
    st.lists(st.integers(10, 30).map("pg{}".format), unique=True, max_size=3),
    st.lists(st.sampled_from(["cshim", "pg_test", "serde"]), unique=True, max_size=3),
)
def test_the_one_major(
    data: st.DataObject, majors: list[str], others: list[str]
) -> None:
    """The feature when there is exactly one, else empty."""
    default = data.draw(st.permutations(majors + others))
    metadata = {
        "packages": [
            {"name": "other", "features": {"default": ["pg99"]}},
            {"name": "ext", "features": {"default": default}},
        ]
    }
    assert pe.default_major(pe.read_metadata(metadata), "ext") == (
        majors[0] if len(majors) == 1 else ""
    )
