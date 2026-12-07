"""The one answer across one language's audit:mutants shards (#1355, #2191).

The body of each language's totals job in repo-mutants.yml.

repo-mutants.yml runs a language's leg as a matrix of shards
(MUTANTS_SHARD=k/n, 1 <= k <= n, #2199), each printing its own
survivors and summary line. The measure is still one answer — no
unexplained survivor in the WHOLE population — so this reads what
every shard wrote and states the totals: mutants, killed, survived,
excluded.

    belt mutation-totals <directory> <language>

ONE LANGUAGE PER CALL: each language has its own shard jobs and its
own totals job, so a red names its language at the job level. Each
shard's summary arrives as its own artifact, so the directory holds
one subdirectory per shard and, in each, `<language>.tsv`:

    k/n <TAB> mutants <TAB> killed <TAB> survived <TAB> excluded <TAB> whole|shard
    k/n <TAB> skipped

The sixth column says what the excluded count covers (#2153). `whole`:
the whole population's figure, which every shard repeats, so it is
taken once and the shards must agree (Rust, Go, Python). `shard`: the
shard's own files' figure, so the shards' counts are summed
(TypeScript, shared out by file).

Red, by name, when a shard of n is missing (a shard that died, or whose
run judged nothing, writes no file), when shards disagree about n,
about adoption, about what the excluded count covers, or about a
`whole` excluded count, when the judged shards together hold no
mutant (each shard may hold none; the population may not), and when
any survivor exists. No language is written here.

Numbers are read the way awk read them when this was shell: the
leading integer of a field, or 0 where it has none.
"""

from __future__ import annotations

import argparse
import itertools
import os
import re
from pathlib import Path

from belt import decoded, findings

# The task this command reports for, where mise named none (#1934).
TASK = "audit:mutants"
EXIT_RED = 1
COVERS = ("whole", "shard")
_LEADING = re.compile(r"\s*([-+]?\d+)")


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    directory: str
    language: str


def number(field: str) -> int:
    """Read a field as awk did: its leading integer, else 0.

    Returns:
        The integer.

    """
    found = _LEADING.match(field)
    return int(found.group(1)) if found else 0


def shard_order(row: str) -> tuple[int, str]:
    """Order rows as `sort -n` did: leading number, then the whole row.

    Returns:
        The sort key.

    """
    return number(row), row


def rows(directory: Path, language: str) -> list[str]:
    """Read every shard's `<language>.tsv` under the directory, in shard order.

    No artifact at all means download-artifact makes no directory:
    that is no rows, never a crash — measured on the canon's first
    run (44208357536), which died on "No such file or directory" with
    nothing named.

    Returns:
        The rows, sorted by their leading shard number, then whole.

    """
    if not directory.is_dir():
        return []
    files = sorted(p for p in directory.rglob(f"{language}.tsv") if p.is_file())
    text = "".join(decoded.load_text(p.read_bytes()) for p in files).rstrip("\n")
    if not text:
        return []
    return sorted(text.split("\n"), key=shard_order)


class Tally:
    """What the shards' rows add up to, and every refusal on the way."""

    def __init__(self, language: str, first: str) -> None:
        """Start an empty tally for one language.

        `first` is the first row in shard order: its n is the one every
        row must state.
        """
        self.language = language
        self.refusals: list[str] = []
        self.n = first.partition("\t")[0].partition("/")[2]
        self.seen: set[str] = set()
        # Whether each shard that reported judged its mutants: one answer
        # across the population, or a refusal.
        self.adopted: set[bool] = set()
        self.mutants = 0
        self.killed = 0
        self.survived = 0
        self.covers: str | None = None
        self.excluded: str | None = None

    def add(self, row: str) -> None:
        """Take one shard's row, or refuse it by name."""
        # The six columns, each "" where the row stops short.
        shard_of, mutants, killed, survived, excluded, covers = itertools.islice(
            itertools.chain(row.split("\t"), itertools.repeat("")), 6
        )
        k, _, n = shard_of.partition("/")
        if n != self.n:
            self.refusals.append(f"shards disagree about n ({self.n}, {n})")
            return
        if k in self.seen:
            self.refusals.append(f"shard {shard_of} reported twice")
            return
        self.seen.add(k)
        skipped = mutants == "skipped"
        self.adopted.add(not skipped)
        if skipped:
            return
        self.mutants += number(mutants)
        self.killed += number(killed)
        self.survived += number(survived)
        self.exclusions(shard_of, excluded, covers)

    def exclusions(self, shard_of: str, excluded: str, covers: str) -> None:
        """Take one judged row's excluded count, by what it covers (#2153)."""
        if covers not in COVERS:
            self.refusals.append(
                f'shard {shard_of} says its excluded count covers "{covers}",'
                " not whole or shard"
            )
            return
        if self.covers is None:
            self.covers = covers
        elif covers != self.covers:
            self.refusals.append(
                f"shards disagree about what excluded covers ({self.covers}, {covers})"
            )
            return
        if self.excluded is None:
            self.excluded = str(number(excluded)) if covers == "shard" else excluded
        elif covers == "shard":
            self.excluded = str(number(self.excluded) + number(excluded))
        elif excluded != self.excluded:
            self.refusals.append(
                f"shards disagree about excluded ({self.excluded}, {excluded})"
            )

    def close(self) -> None:
        """Refuse what only the whole set of rows can show."""
        if len(self.adopted) > 1:
            self.refusals.append("some shards skipped and some judged")
        self.refusals.extend(
            f"shard {k}/{self.n} reported nothing — it died or judged nothing"
            for k in range(1, number(self.n) + 1)
            if str(k) not in self.seen
        )


def verdict(tally: Tally, label: str) -> int:
    """Say the totals, or each refusal and any survivor as a finding.

    A refusal leaves the population unknown, so what only the whole
    population can say (not adopted, no mutant, the totals) is said
    only past none; a survivor in a shard that reported is red
    whatever else is.

    Returns:
        0 when green or not adopted, else 1.

    """
    lang, n = tally.language, tally.n
    red = bool(tally.refusals)
    for refusal in tally.refusals:
        findings.finding(lang, refusal)
    if not red:
        if not any(tally.adopted):
            print(f"{label}: not adopted, skipped in all {n} shards")
        elif not tally.mutants:
            findings.finding(
                lang, f"no shard mutated anything — across {n} shards, 0 mutants"
            )
            red = True
        else:
            print(
                f"{label}: across {n} shards: {tally.mutants} mutants,"
                f" {tally.killed} killed, {tally.survived} survived,"
                f" {tally.excluded} excluded",
                flush=True,
            )
    if tally.survived:
        findings.finding(lang, "red — the survivors are named in their shards' logs")
        red = True
    return EXIT_RED if red else 0


def main(argv: list[str]) -> int:
    """Total one language's shards.

    Returns:
        0 when every shard reported and nothing survived, or when every
        shard skipped; 1 on any refusal or survivor.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutation-totals",
        description="State the one answer across a language's mutation shards",
    )
    parser.add_argument(
        "directory",
        metavar="<directory of per-shard summaries>",
        help="the downloaded artifacts, one subdirectory per shard",
    )
    parser.add_argument(
        "language", metavar="<language>", help="the leg whose rows are read"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    os.environ.setdefault("MISE_TASK_NAME", TASK)
    lang = args.language
    found = rows(Path(args.directory), lang)
    if not found:
        findings.finding(
            lang, "no shard reported a summary — every shard died before its last line"
        )
        return EXIT_RED
    tally = Tally(lang, found[0])
    for row in found:
        tally.add(row)
    tally.close()
    return verdict(tally, f"{TASK}: {lang}")
