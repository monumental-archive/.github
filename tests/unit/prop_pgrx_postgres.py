"""pgrx_postgres.py's plan, on listings nobody wrote down.

The properties of `test_pgrx_postgres.py`'s fixed rows (#1548), over
generated `mise ls` listings, installs and declared majors:

- Invariance (V): only an active entry is a pin, and only an
  installed one serves; the majors served are the leading components
  of those versions, in whatever order the listing comes.
- Refusal (R): `pinned` reads any listing, whatever its versions say
  (#1555: a version `²` passed `isdigit` and `int()` raised), and refuses
  by name a number no major can be (#3666: `int()` takes no more than 4300
  digits).
- Invariance (V): a plan is all or nothing: each declared major's
  `pg_config`, in order, when every one is pinned with one, and none
  at all, with one finding per major missing, when any is not. An
  install holds its `pg_config` at its top, one directory down, both or
  nowhere, and the one at its top is taken.
- Invariance (V): the gate's plan gives the majors of its cells, in
  order, `[]` none; any other document is refused by name.
- Refusal (R): `resolved` on any majors and any listing gives a path for
  each major, or is the one refusal.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from decimal import Decimal
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt import pgrx_postgres as pp
from tests.support import prop_mise_listing
from tests.support.outcome import outcome
from tests.support.prop_damaged import broken
from tests.support.prop_mise_listing import Entry, listings

MAJOR = st.integers(13, 19)
VERSION: st.SearchStrategy[str] = st.tuples(
    MAJOR, st.integers(0, 20), st.integers(0, 9)
).map(lambda v: "{}.{}.{}".format(*v))
PG_CONFIG = Path("bin", "pg_config")
# Where an install holds its pg_config: at its top, or one directory down,
# as theseus-rs's archives unpack; a directory of the name is not one.
SHAPES = {
    "top": ("bin/pg_config",),
    "nested": ("postgresql-18-aarch64/bin/pg_config",),
    "both": ("bin/pg_config", "a/bin/pg_config"),
    "two": ("b/bin/pg_config", "a/bin/pg_config"),
    "directory": ("bin/pg_config/x",),
    "empty": ("lib/x",),
    "gone": (),
}
# The one an install of each shape is served by.
SERVED = {
    "top": "bin/pg_config",
    "nested": "postgresql-18-aarch64/bin/pg_config",
    "both": "bin/pg_config",
    "two": "a/bin/pg_config",
}


def entry(version: str) -> Entry:
    """Write one active, installed version.

    Returns:
        The entry.

    """
    return Entry(version=version, active=True, installed=True, install_path="")


# Active pins, installed or not.
@given(st.data(), listings(VERSION))
def test_active_installed_serve_in_any_order(
    data: st.DataObject, listing: list[Entry]
) -> None:
    """Served majors and absent versions, whatever the order."""
    shuffled = data.draw(st.permutations(listing))
    served = prop_mise_listing.pinned(listing)
    majors = {int(e["version"].split(".")[0]) for e in served}
    waiting = prop_mise_listing.pinned(listing, installed=False)
    uninstalled = sorted(e["version"] for e in waiting)
    for order in (listing, shuffled):
        found, absent = pp.pinned(pp.entries(order))
        assert set(found) == majors
        assert sorted(absent) == uninstalled


# Any listing is read.
@given(listings(st.text(max_size=8), max_size=4))
@example([entry("²")])
@example([entry("٣")])
@example([entry("9" * 5000)])
def test_any_versions(listing: list[Entry]) -> None:
    """Every major is one of the versions' own, or one of them is refused."""
    pins = outcome(lambda: pp.pinned(pp.entries(listing)))
    if isinstance(pins, findings.RefusedError):
        assert str(pins).endswith(" names no Postgres major")
        return
    found, _ = pins
    heads = [e["version"].partition(".")[0].lstrip("0") for e in listing]
    assert {str(major) for major in found} <= {head or "0" for head in heads}


# Every major, or none.
@given(
    st.lists(MAJOR, min_size=1, max_size=4),
    st.dictionaries(MAJOR, st.sampled_from(sorted(SHAPES)), max_size=6),
)
def test_all_or_nothing(declared: list[int], installs: dict[int, str]) -> None:
    """Every declared major's pg_config, or one refusal that names each not had."""
    with tempfile.TemporaryDirectory() as scratch:
        listing: list[dict[str, object]] = []
        for major, shape in installs.items():
            root = Path(scratch, str(major))
            for name in SHAPES[shape]:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).touch()
            listing.append({**entry(f"{major}.1.0"), "install_path": str(root)})
        spelled = ",".join(map(str, declared))
        lacking = [m for m in declared if installs.get(m) not in SERVED]
        try:
            configs = pp.resolved(spelled, json.dumps(listing).encode())
        except findings.RefusedError as refused:
            assert lacking
            said = [line for line in refused.detail if line.startswith("pg")]
            assert [line.split()[0] for line in said] == [f"pg{m}" for m in lacking]
            absent = [" no Postgres " in line for line in said]
            assert absent == [m not in installs for m in lacking]
        else:
            assert not lacking
            assert configs == [
                Path(scratch, str(m), SERVED[installs[m]]) for m in declared
            ]


# Any majors and any listing.
@given(
    st.text(max_size=8) | st.lists(MAJOR).map(lambda m: ",".join(map(str, m))),
    listings(VERSION).flatmap(broken).map(json.dumps).map(str.encode)
    | st.binary(max_size=20),
)
@example("9" * 5000, b"[]")
@example("²", b"[]")
def test_resolved_answers_or_refuses(majors: str, listed: bytes) -> None:
    """A path for each major named, or the refusal; the majors name one at least."""
    configs = outcome(lambda: pp.resolved(majors, listed))
    assert configs
    assert isinstance(configs, list) or str(configs)


# A major's digits: every number a major can be, and no other.
@given(st.integers(0, 3 * pp.LARGEST), st.integers(0, 1))
@example(pp.LARGEST, 0)
@example(pp.LARGEST + 1, 0)
@example(10**4300, 0)
def test_a_major_is_a_number_postgres_can_give(number: int, zeros: int) -> None:
    """Up to the largest its version number holds; past it, refused by name."""
    text = "0" * zeros + Decimal(number).to_eng_string()
    read = outcome(lambda: pp.major(text, "it"))
    if isinstance(read, findings.RefusedError):
        assert str(read) == "'it' names no Postgres major"
        assert number > pp.LARGEST or len(text) > len(str(pp.LARGEST))
    else:
        assert read == number
        assert number <= pp.LARGEST


def cells(versions: list[str]) -> dict[str, object]:
    """Write the matrix `mise run --matrix-json` prints for these pins.

    Returns:
        The document.

    """
    return {"include": [{pp.PACKAGE: version, "name": "pg"} for version in versions]}


# The gate's plan: its majors, in order.
@given(st.lists(VERSION, max_size=5))
def test_the_plan_is_its_cells_majors(versions: list[str]) -> None:
    """One for each cell; `[]`, which mise prints for none, is none."""
    want = [int(version.split(".")[0]) for version in versions]
    assert pp.planned(json.dumps(cells(versions))) == want
    assert pp.planned("[]") == []


@given(
    st
    .lists(VERSION | st.text(max_size=6), min_size=1, max_size=3)
    .map(cells)
    .flatmap(broken)
    .map(json.dumps)
    | st.text(max_size=20)
)
@example(json.dumps(cells(["9" * 5000])))
@example(json.dumps(cells(["018.1"])))
def test_another_plan_is_refused_by_name(text: str) -> None:
    """Majors, each from 1, or the reader's own refusal."""
    majors = outcome(lambda: pp.planned(text))
    if isinstance(majors, list):
        assert all(major >= 1 for major in majors)
    else:
        assert isinstance(majors, decoded.UndecodableError)
