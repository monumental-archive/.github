"""support.py's fixture environment, under environments nobody wrote down.

The properties of `test_support.py`'s fixed rows (#1548), over
generated suite environments and overrides:

- Invariance (V): whatever the suite's environment holds, the fixture
  gets only the allow-list's names, HOME and the harness identity;
  no `GIT_*` value of the suite's reaches it (#857); an allow-listed
  name keeps the suite's value; and an override always wins.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import os

import pytest
from hypothesis import example
from hypothesis import strategies as st

from belt.testing.typed_hypothesis import given
from tests import support

IDENTITY = {
    "GIT_EDITOR": "true",
    "GIT_AUTHOR_NAME": support.IDENTITY_NAME,
    "GIT_AUTHOR_EMAIL": support.IDENTITY_EMAIL,
    "GIT_COMMITTER_NAME": support.IDENTITY_NAME,
    "GIT_COMMITTER_EMAIL": support.IDENTITY_EMAIL,
}
NAME = st.one_of(
    st.sampled_from(sorted(support.INHERITED)),
    st.sampled_from(["HOME", "VERSION", "GIT_DIR", "GIT_INDEX_FILE", *IDENTITY]),
    st.from_regex(r"[A-Z][A-Z0-9_]{0,10}", fullmatch=True),
)
VALUE = st.text(
    st.characters(blacklist_characters="\x00", blacklist_categories=["Cs"]),
    max_size=10,
)
ENVIRON = st.dictionaries(NAME, VALUE, max_size=10)
OVERRIDES = st.dictionaries(
    st.from_regex(r"[A-Z][A-Z0-9_]{0,10}", fullmatch=True), VALUE, max_size=3
)
# A repository's git variables in the caller's environment, no override.
LEAKING: dict[str, str] = {"GIT_DIR": "/real/.git", "VERSION": "1.0"}
NO_OVERRIDE: dict[str, str] = {}


def assert_each_from_its_source(
    got: dict[str, str], environ: dict[str, str], overrides: dict[str, str]
) -> None:
    """Assert each variable came from its source: override, identity, caller."""
    for name, value in overrides.items():
        assert got[name] == value
    for name, value in IDENTITY.items():
        if name not in overrides:
            assert got[name] == value
    for name in support.INHERITED:
        if name not in overrides:
            assert got.get(name) == environ.get(name)


# Nothing reaches a fixture that the allow-list does not name.
@given(ENVIRON, OVERRIDES, st.one_of(st.none(), st.just("/fixture/home")))
@example(LEAKING, NO_OVERRIDE, None)
def test_only_the_allow_list_reaches_it(
    environ: dict[str, str], overrides: dict[str, str], home: str | None
) -> None:
    """Allow-list, HOME and identity; overrides last."""
    with pytest.MonkeyPatch.context() as patched:
        for name in list(os.environ):
            patched.delenv(name)
        for name, value in environ.items():
            patched.setenv(name, value)
        got = support.environment(home, **overrides)
    # ORG_CANON_DIR is the package's canon, set for every fixture.
    allowed = (
        set(support.INHERITED)
        | {"HOME", "ORG_CANON_DIR"}
        | set(IDENTITY)
        | set(overrides)
    )
    assert set(got) <= allowed
    assert_each_from_its_source(got, environ, overrides)
    if "HOME" not in overrides:
        assert got.get("HOME") == (home if home is not None else environ.get("HOME"))
    for name in got:
        if name.startswith("GIT_") and name not in overrides:
            assert name in IDENTITY
