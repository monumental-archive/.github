"""gate_cache_key.py's cache names, on inputs nobody wrote down.

The properties of `tests/unit/test_gate_cache_key.py`'s fixed rows (#1548), over
generated install lists, environments and pins:

- Invariance (V): an install list's digest does not depend on the
  order of its tools, the flags among them or the whitespace between
  them, and changes when a tool is added.
- Invariance (V): the key always begins with the fallback prefix, is
  the same at any two moments of one period, and changes when the
  mise version, the belt's lock, the config digest, the install list or
  the mutation tools change.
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

TOOL = st.from_regex(r"[a-z][a-z0-9:@.-]{0,10}", fullmatch=True)
FLAG = st.sampled_from(["-y", "--locked", "-q"])
SPACE = st.sampled_from([" ", "  ", "\t", "\n"])
HEX = st.from_regex(r"[0-9a-f]{8}", fullmatch=True)
VERSION = st.from_regex(r"20[0-9]{2}\.[0-9]{1,2}\.[0-9]{1,2}", fullmatch=True)
PERIOD = gk.PERIOD_SECONDS


def spelt(data: st.DataObject, tools: list[str]) -> str:
    """Write tools in any order with flags and whitespace among them.

    Returns:
        An install_args string.

    """
    words = data.draw(st.permutations([*tools, *data.draw(st.lists(FLAG, max_size=3))]))
    return "".join(data.draw(SPACE) + w for w in words) + data.draw(SPACE)


# The digest is of the set of tools.
@given(st.data(), st.lists(TOOL, unique=True, max_size=6))
def test_order_flags_and_space_do_not_matter(
    data: st.DataObject, tools: list[str]
) -> None:
    """Two spellings of the same tools, one digest."""
    one = gk.install_digest(spelt(data, tools))
    two = gk.install_digest(spelt(data, tools))
    assert one == two
    assert (not one) == (not tools)


@given(st.data(), st.lists(TOOL, unique=True, max_size=6), TOOL)
def test_another_tool_changes_it(
    data: st.DataObject, tools: list[str], extra: str
) -> None:
    """Adding a tool is a different digest."""
    if extra in tools:
        return
    assert gk.install_digest(spelt(data, tools)) != gk.install_digest(
        spelt(data, [*tools, extra])
    )


ENV: st.SearchStrategy[dict[str, str]] = st.fixed_dictionaries(
    {},
    optional={
        "ImageOS": st.sampled_from(["ubuntu24", "macos15"]),
        "MISE_ENV": st.sampled_from(["ci", "a,b"]),
    },
)


# One key per input, stable within a period.
@given(ENV, VERSION, HEX, st.integers(0, 1000), st.lists(TOOL, max_size=3))
def test_prefix_and_period(
    env: dict[str, str],
    version: str,
    belt: str,
    period: int,
    tools: list[str],
) -> None:
    """The prefix leads; the period's first and last second agree."""
    install = " ".join(tools)
    start = gk.Facts(version, "linux-x64", period * PERIOD, "c0", belt, (), "/data")
    end = start._replace(now=(period + 1) * PERIOD - 1)
    one = gk.names("tools", env, start, install)
    assert one["key"].startswith(one["prefix"])
    assert one == gk.names("tools", env, end, install)


@given(
    ENV,
    VERSION,
    HEX,
    st.sampled_from(["version", "belt", "config", "install", "period", "tools"]),
)
def test_each_input_moves_the_key(
    env: dict[str, str], version: str, belt: str, what: str
) -> None:
    """Change one input, a different key."""
    facts = gk.Facts(version, "linux-x64", 0.0, "c0", belt, (), "/data")
    before = gk.names("tools", env, facts, "a b")["key"]
    install = "a b"
    if what == "version":
        facts = facts._replace(version=version + "1")
    elif what == "belt":
        facts = facts._replace(belt=belt + "0")
    elif what == "config":
        facts = facts._replace(config=facts.config + "f")
    elif what == "tools":
        facts = facts._replace(tools=("cargo:cargo-mutants",))
    elif what == "install":
        install = "a b c"
    else:
        facts = facts._replace(now=float(PERIOD))
    assert gk.names("tools", env, facts, install)["key"] != before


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
