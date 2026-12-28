"""gate_cache_key.py's cache names, on inputs nobody wrote down.

The properties of `tests/unit/test_gate_cache_key.py`'s fixed rows (#1548), over
generated environments and pins:

- Invariance (V): the key always begins with the fallback prefix, is
  the same at any two moments of one period, and changes when the
  mise version or the config digest change.
- Refusal (R): `answered` reads any answer of mise's and gives the
  version and the data directory it holds, or its refusal.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded
from belt import gate_cache_key as gk

VERSION = st.from_regex(r"20[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,2}", fullmatch=True)
PERIOD = gk.PERIOD_SECONDS


ENV: st.SearchStrategy[dict[str, str]] = st.fixed_dictionaries(
    {},
    optional={
        "ImageOS": st.sampled_from(["ubuntu24", "macos15"]),
        "MISE_ENV": st.sampled_from(["ci", "a,b"]),
    },
)


# One key per input, stable within a period.
@given(ENV, VERSION, st.integers(0, 1000))
def test_prefix_and_period(env: dict[str, str], version: str, period: int) -> None:
    """The prefix leads; the period's first and last second agree."""
    start = gk.Facts(version, "linux-x64", period * PERIOD, "c0", "/data")
    end = start._replace(now=(period + 1) * PERIOD - 1)
    one = gk.names("tools", env, start)
    assert one["key"].startswith(one["prefix"])
    assert one == gk.names("tools", env, end)


@given(ENV, VERSION, st.sampled_from(["version", "config", "period"]))
def test_each_input_moves_the_key(env: dict[str, str], version: str, what: str) -> None:
    """Change one input, a different key."""
    facts = gk.Facts(version, "linux-x64", 0.0, "c0", "/data")
    before = gk.names("tools", env, facts)["key"]
    if what == "version":
        facts = facts._replace(version=version + "1")
    elif what == "config":
        facts = facts._replace(config=facts.config + "f")
    else:
        facts = facts._replace(now=float(PERIOD))
    assert gk.names("tools", env, facts)["key"] != before


# Any answer: the version and the directory it holds, or the refusal.
JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=20),
    lambda held: (
        st.lists(held, max_size=3)
        | st.dictionaries(st.text(max_size=8), held, max_size=3)
    ),
    max_leaves=6,
)
WORD = VERSION.map(lambda v: f"{v} linux-x64 (2026-12-23)")


@given(st.binary(max_size=60) | JSON.map(lambda a: json.dumps(a).encode()))
@example(b"")
@example(b"\xff")
def test_an_answer_that_is_not_mises_is_refused(source: bytes) -> None:
    """Whatever was printed: the decoder's refusal, and no other end."""
    try:
        got = gk.answered(source)
    except decoded.UndecodableError:
        return
    assert got.data in source.decode()


@given(WORD | JSON, st.text(max_size=20) | JSON)
def test_an_answer_gives_what_it_holds_or_its_refusal(
    version: object, data: object
) -> None:
    """The release that opens the version, and the directory unchanged."""
    source = json.dumps({"version": version, "dirs": {"data": data}}).encode()
    try:
        got = gk.answered(source)
    except decoded.UndecodableError:
        return
    assert got.data == data
    assert isinstance(version, str)
    assert version.startswith(f"{got.version} ")
