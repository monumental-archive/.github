"""mutation_totals.py's one answer, on shards nobody wrote down.

The properties of `test_mutation_totals.py`'s fixed rows (#3660), each over
a directory of shards' summaries as the totals job downloads one:

- Round trip (T): a field's number is its leading integer, else 0, whatever
  stands before and after it.
- Invariance (V): a population every shard of which reported is totalled:
  each count summed, a `whole` excluded count taken once and a `shard` one
  summed; green exactly where it holds a mutant and no survivor. One every
  shard skipped is green, by name. The files' places change nothing.
- Invariance (V): each thing that leaves the population unknown (a shard
  missing, reported twice, of another n, skipped beside one that judged,
  counting exclusions of another kind, or repeating another `whole` count;
  a row that names no shard) is red by its own words, and no totals are said.
- Refusal (R): any text is answered 0 or 1, or with a refusal, and each row
  of it that names no shard is red as one.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded
from belt import mutation_totals as mt
from tests.support.ended import Ended, ended

LABEL = "audit:mutants: rust"
COUNT = st.integers(0, 30)
MOST = 12


def total(files: list[bytes], *, named: str = "rust.tsv") -> Ended:
    """Total one language's summaries, each in an artifact of its own.

    Returns:
        How the command ended.

    """
    with tempfile.TemporaryDirectory() as scratch:
        for number, content in enumerate(files):
            folder = Path(scratch) / f"{number}"
            folder.mkdir()
            (folder / named).write_bytes(content)
        return ended("audit:mutants", lambda: mt.main([scratch, "rust"]))


# awk's reading of a field: blanks, a sign, digits, then anything.
@given(
    st.sampled_from(["", " ", "\t ", "x"]),
    st.sampled_from(["", "-", "+"]),
    st.one_of(st.just(""), st.integers(0, 10**6).map(str)),
    st.sampled_from(["", "x", "x7", ".5", "/4", "\u0663"]),
)
@example("", "", "", "\u0663")
def test_a_number_is_a_fields_leading_integer(
    before: str, sign: str, digits: str, after: str
) -> None:
    """The integer the field begins with, blanks aside; 0 where it has none."""
    leads = digits and before != "x"
    want = int(f"{sign}{digits}") if leads else 0
    assert mt.number(f"{before}{sign}{digits}{after}") == want


class Shard(NamedTuple):
    """One shard's counts, or a shard that skipped where they are None."""

    counts: tuple[int, int, int] | None
    excluded: int


class Population(NamedTuple):
    """Every shard of one language, and what their excluded counts cover."""

    shards: list[Shard]
    covers: str

    def row(self, k: int, *, n: int | None = None, covers: str = "") -> str:
        """Spell shard k's row, as its leg writes it.

        Returns:
            The row, its n and its last column those given where one is.

        """
        counts, excluded = self.shards[k - 1]
        name = f"{k}/{n or len(self.shards)}"
        if counts is None:
            return f"{name}\tskipped"
        fields = [name, *map(str, counts), str(excluded), covers or self.covers]
        return "\t".join(fields)


def draw_population(draw: st.DrawFn) -> Population:
    """Draw a population every shard of which judged its part.

    Returns:
        The population: a `whole` excluded count is one figure.

    """
    covers = draw(st.sampled_from(mt.COVERS))
    whole = draw(COUNT)
    survived = st.one_of(st.just(0), COUNT)
    shards = draw(
        st.lists(st.tuples(COUNT, survived, COUNT), min_size=1, max_size=MOST)
    )
    return Population(
        [
            Shard((killed + left, killed, left), whole if covers == "whole" else own)
            for killed, left, own in shards
        ],
        covers,
    )


POPULATION = st.composite(draw_population)()


def said(population: Population) -> str:
    """Say a population's totals.

    Returns:
        The words, after the leg's label.

    """
    counts = [shard.counts or (0, 0, 0) for shard in population.shards]
    mutants, killed, survived = (sum(column) for column in zip(*counts, strict=True))
    own = [shard.excluded for shard in population.shards]
    excluded = own[0] if population.covers == "whole" else sum(own)
    return (
        f"across {len(own)} shards: {mutants} mutants, {killed} killed,"
        f" {survived} survived, {excluded} excluded"
    )


# Every shard reported: the answer is the sum's.
@given(st.data(), POPULATION)
def test_a_whole_population_is_totalled(
    data: st.DataObject, population: Population
) -> None:
    """Green with a mutant and no survivor, wherever each file stood."""
    n = len(population.shards)
    rows = [population.row(k) for k in range(1, n + 1)]
    ran = total([f"{row}\n".encode() for row in data.draw(st.permutations(rows))])
    counts = [shard.counts or (0, 0, 0) for shard in population.shards]
    line = f"{LABEL}: {said(population)}"
    if not sum(mutants for mutants, _, _ in counts):
        none = f"no shard mutated anything — across {n} shards, 0 mutants"
        assert ran == (1, "", f"{LABEL}: {none}\n")
    elif any(survived for _, _, survived in counts):
        assert ran == (1, "", f"{line}\n")
    else:
        assert ran == (0, f"{line}\n", "")


@given(st.integers(1, MOST))
def test_a_language_no_shard_judged_is_not_adopted(n: int) -> None:
    """Every shard skipped: green, and said."""
    ran = total([f"{k}/{n}\tskipped\n".encode() for k in range(1, n + 1)])
    why = f"not adopted, skipped in all {n} shards"
    assert ran == (0, f"{LABEL}: {why}\n", "")


# What each fault does to shard k's row, and the refusal it earns.
@given(
    st.data(),
    POPULATION,
    st.sampled_from([
        *("missing", "twice", "n", "name", "skipped", "covers", "kind", "whole")
    ]),
)
def test_an_unknown_population_is_red_by_name(
    data: st.DataObject, population: Population, fault: str
) -> None:
    """The one fault's words, first among the refusals, and no totals."""
    # A second shard, for the faults that take two to disagree.
    shards = [*population.shards, population.shards[0]]
    population = population._replace(shards=shards)
    n = len(shards)
    k = data.draw(st.integers(2, n))
    rows = {at: population.row(at) for at in range(1, n + 1)}
    other = "shard" if population.covers == "whole" else "whole"
    extra: list[str] = []
    match fault:
        case "missing":
            del rows[k]
            why = f"shard {k}/{n} reported nothing — it died or judged nothing"
        case "twice":
            extra = [rows[k]]
            why = f"shard {k}/{n} reported twice"
        case "n":
            rows[k] = population.row(k, n=n + 1)
            why = f"shards disagree about n ({n}, {n + 1})"
        case "name":
            names = ["whole", "1", "1/x", f"{k}/1", f"0/{n}"]
            name = data.draw(st.sampled_from(names))
            extra = [f"{name}\t3\t3\t0\t0\twhole"]
            why = f'a row names no shard: "{name}" (k/n, 1 <= k <= n)'
        case "skipped":
            rows[k] = f"{k}/{n}\tskipped"
            why = "some shards skipped and some judged"
        case "covers":
            words = data.draw(st.sampled_from(["", "Whole", "all", "shard "]))
            rows[k] = population.row(k).rpartition("\t")[0] + f"\t{words}"
            why = (
                f'shard {k}/{n} says its excluded count covers "{words}",'
                " not whole or shard"
            )
        case "kind":
            rows[k] = population.row(k, covers=other)
            why = (
                "shards disagree about what excluded covers"
                f" ({population.covers}, {other})"
            )
        case _:
            alike, one_more = (
                Population([shard._replace(excluded=e) for shard in shards], "whole")
                for e in (7, 8)
            )
            rows = {at: alike.row(at) for at in rows} | {k: one_more.row(k)}
            why = "shards disagree about excluded (7, 8)"
    ran = total([f"{row}\n".encode() for row in [*rows.values(), *extra]])
    assert (ran.status, ran.out) == (1, "")
    assert ran.err.startswith(f"{LABEL}: {why}\n")


# A row's own characters, its n kept to two digits: a shard is named for each.
ROWS = st.text("0123/ \t\n-+xwholesardkip", max_size=40).filter(
    lambda text: not re.search(r"/\s*\+?\d{3}", text)
)


def a_shard(name: str) -> bool:
    """Whether a row's first field is k/n, 1 <= k <= n, blanks around it aside.

    Returns:
        True for a shard's name.

    """
    found = re.fullmatch(r"([1-9][0-9]*)/([1-9][0-9]*)", name.strip())
    return found is not None and int(found[1]) <= int(found[2])


@given(st.lists(st.one_of(ROWS.map(str.encode), st.binary(max_size=12)), max_size=3))
@example([b"1/1\t" + b"1" * 5000 + b"\t0\t0\t0\twhole"])
@example([b"1\t3\t3\t0\t0\twhole"])
@example([b"9/1\t3\t3\t0\t0\twhole\n", b"1/1\t5\t5\t0\t0\twhole\n"])
def test_any_summary_is_answered(files: list[bytes]) -> None:
    """Green or red, each row that names no shard with it: never a traceback."""
    ran = total(files)
    said = ran.err.count("names no shard")
    # Refused whole where a file or a number does not read, and then no row is.
    if said or not ran.status:
        text = b"".join(files).decode().replace("\r\n", "\n").rstrip("\n")
        names = [row.partition("\t")[0] for row in text.split("\n")]
        assert said == sum(not a_shard(name) for name in names)
    assert ran.status in {0, 1}
    assert bool(ran.err) == bool(ran.status)


@given(st.integers(4301, 5000))
def test_a_number_python_does_not_read_is_refused(digits: int) -> None:
    """The interpreter's own words, as the belt's one refusal."""
    with pytest.raises(decoded.UndecodableError, match="Exceeds the limit"):
        mt.number("1" * digits)


# Another language's file is not read, and a directory may not be there.
@given(st.lists(st.binary(max_size=8), max_size=2))
def test_no_summary_of_the_language_is_refused(files: list[bytes]) -> None:
    """The one refusal, whatever other files the directory holds."""
    ran = total(files, named="go.tsv")
    why = "no shard reported a summary — every shard died before its last line"
    assert ran == (1, "", f"{LABEL}: {why}\n")
    with tempfile.TemporaryDirectory() as scratch:
        assert mt.rows(Path(scratch) / "absent", "rust") == []
