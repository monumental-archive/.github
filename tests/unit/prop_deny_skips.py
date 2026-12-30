"""deny_skips.py's variants, on deny.toml files nobody wrote down.

The properties of `test_deny_skips.py`'s fixed rows (#1555), over
generated `[bans]` tables:

- Invariance (V): `entries` lists every `skip` and `skip-tree` entry
  in declaration order, version kept, whichever spelling (bare string
  or table) the entry uses.
- Round trip (T): each skip's variant is still TOML, and reads back
  as the same config with exactly that one entry gone: every other
  skip, the same crate's skip at another version, and every `deny`
  entry naming the crate, kept. Names that share a prefix (`foo`,
  `foo-bar`) never take each other's line, and an entry written twice is
  two skips, each variant losing its own. This found that every line
  naming the crate was dropped, deny entries and other versions too.
- Refusal (R): a skip in an array written on one line, which no line can
  be dropped for, is refused by name and never tested against a variant
  that kept it (.github#3659); so is a policy that does not read.

Every array is laid out as `lint:toml` leaves it: on one line, or an entry
to a line.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt import deny_skips as ds
from tests.support.outcome import outcome

NAME = st.from_regex(r"[a-z][a-z0-9_-]{0,8}", fullmatch=True)
VERSION = st.one_of(st.just(""), st.from_regex(r"@[0-9]\.[0-9]{1,2}", fullmatch=True))


class Drawn(NamedTuple):
    """A deny.toml: its text, its skips, the crates denied, its short arrays.

    `skips` is each (key, spec) in the order the config declares them, and
    `inline` the keys whose array is on one line.
    """

    text: str
    skips: list[tuple[str, str]]
    denied: list[str]
    inline: frozenset[str] = frozenset()


def draw_config(draw: st.DrawFn) -> Drawn:
    """Draw a deny.toml, an entry of it written once or more.

    Returns:
        The config.

    """
    names = draw(st.lists(NAME, min_size=1, max_size=4, unique=True))
    spec = st.tuples(st.sampled_from(names), VERSION).map("".join)
    specs = draw(st.lists(spec, max_size=4))
    specs += draw(st.lists(st.sampled_from(specs), max_size=3)) if specs else []
    entries: dict[str, list[str]] = {"skip": [], "skip-tree": []}
    skips: dict[str, list[str]] = {"skip": [], "skip-tree": []}
    for each in specs:
        key = draw(st.sampled_from(ds.SKIP_KEYS))
        table = f'{{ crate = "{each}", reason = "lag" }}'
        entries[key].append(table if draw(st.booleans()) else f'"{each}"')
        skips[key].append(each)
    denied = draw(st.lists(st.sampled_from([*names, "zz"]), max_size=3, unique=True))
    inline = draw(st.sets(st.sampled_from(ds.SKIP_KEYS)))
    prefix = draw(st.sampled_from(["", "bans."]))
    text = [] if prefix else ["[bans]"]
    text.append(f"{prefix}deny = [")
    text += [f'  {{ crate = "{d}" }},' for d in denied]
    text.append("]")
    for key in draw(st.permutations(ds.SKIP_KEYS)):
        if key in inline:
            text.append(f"{prefix}{key} = [{', '.join(entries[key])}]")
        else:
            numbered = draw(st.booleans())
            text.append(f"{prefix}{key} = [{' # why' if numbered else ''}")
            text += [
                f"  {entry},{f' # {key} {n}' if numbered else ''}"
                for n, entry in enumerate(entries[key])
            ]
            text.append("]")
    ordered = [(key, each) for key in ds.SKIP_KEYS for each in skips[key]]
    return Drawn("\n".join(text) + "\n", ordered, denied, frozenset(inline))


config = st.composite(draw_config)


def gone(drawn: Drawn, variant: str) -> int | None:
    """Find which entry a variant lost, by the number each line ends with.

    Returns:
        The entry's place among the skips, None where its line has no number.

    """
    left = decoded.lines(variant)
    lost = [line for line in decoded.lines(drawn.text) if line not in left]
    _, numbered, place = lost[0].partition(" # ") if lost else ("", "", "")
    if not numbered:
        return None
    key, _, number = place.partition(" ")
    before = sum(k == "skip" for k, _ in drawn.skips) if key == "skip-tree" else 0
    return before + int(number)


def crate(item: object) -> str:
    """Name the crate an entry declares, as written.

    Returns:
        The spec.

    """
    if decoded.is_object(item):
        return decoded.as_str(item.get("crate"), "crate")
    return decoded.as_str(item, "entry")


# One variant per skip, each missing exactly that skip.
@given(config())
def test_entries_in_order(drawn: Drawn) -> None:
    """Every skip and skip-tree entry, in declaration order."""
    found = ds.entries(decoded.load_toml(drawn.text.encode()))
    assert found == drawn.skips


@given(config())
@example(
    Drawn(
        '[bans]\ndeny = [\n  { crate = "foo" },\n]\nskip = [\n  "foo@1.0",\n]\n',
        [("skip", "foo@1.0")],
        ["foo"],
    )
)
@example(
    Drawn(
        '[bans]\ndeny = []\nskip = [\n  "w@0.48",\n  "w@0.52",\n]\n',
        [("skip", "w@0.48"), ("skip", "w@0.52")],
        [],
    )
)
@example(
    Drawn(
        '[bans]\ndeny = []\nskip = [\n  "w", # skip 0\n'
        '  { crate = "w", reason = "lag" }, # skip 1\n]\n',
        [("skip", "w"), ("skip", "w")],
        [],
    )
)
@example(
    Drawn('[bans]\nskip = ["w"]\n', [("skip", "w")], [], frozenset({"skip"})),
)
def test_each_variant_drops_exactly_its_entry(drawn: Drawn) -> None:
    """Each reads back with one skip gone, or the first that cannot is named."""
    fixed = next(((k, s) for k, s in drawn.skips if k in drawn.inline), None)
    with tempfile.TemporaryDirectory() as scratch:
        out = Path(scratch)
        policy = out / "deny.toml"
        policy.write_text(drawn.text)
        if fixed is not None:
            with pytest.raises(findings.RefusedError) as refused:
                ds.variants(str(policy), out)
            assert str(refused.value) == f"cannot isolate {fixed[0]} '{fixed[1]}'"
            return
        written = [
            (spec, path.read_text()) for spec, path in ds.variants(str(policy), out)
        ]
    assert [spec for spec, _ in written] == [spec for _, spec in drawn.skips]
    for index, (_, text) in enumerate(written):
        rest = drawn.skips[:index] + drawn.skips[index + 1 :]
        back = decoded.load_toml(text.encode())
        assert ds.entries(back) == rest
        denied = decoded.as_object(back["bans"], "bans")["deny"]
        assert [crate(i) for i in decoded.as_array(denied, "deny")] == drawn.denied
        assert gone(drawn, text) in {None, index}


@given(st.none() | st.binary())
@example(None)
@example(b"bans = 1")
@example(b"[bans]\nskip = 1")
def test_any_file_is_read_or_refused(content: bytes | None) -> None:
    """A policy that does not read is refused on the file."""
    with tempfile.TemporaryDirectory() as scratch:
        policy = Path(scratch, "deny.toml")
        if content is not None:
            policy.write_bytes(content)
        found = outcome(lambda: ds.variants(str(policy), Path(scratch)))
    if isinstance(found, findings.RefusedError):
        assert found.subject == str(policy)
    else:
        assert found == []
