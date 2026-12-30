"""The one answer across one language's audit:mutants shards (#1355, #2191).

The body of each language's totals job in repo-mutants.yml but Go's, whose
shards judge nothing and whose job gives the verdict itself (#3237).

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
taken once and the shards must agree (Rust). `shard`: the figure of
the shard's own part, so the shards' counts are summed (Python, shared
out by file, and TypeScript, by mutant).

Red, by name, when a shard of n is missing (a shard that died, or whose
run judged nothing, writes no file), when a row names no shard (k/n, as
belt/shard.py reads one, #2199), when shards disagree about n,
about adoption, about what the excluded count covers, or about a
`whole` excluded count, when the judged shards together hold no
mutant (each shard may hold none; the population may not), and when
any survivor exists: the totals are then the finding, not a printed
line. Past a refusal the population is unknown, so no totals are
stated; the shards' own findings name their survivors. No language is
written here.

Numbers are read the way awk read them when this was shell: the
leading integer of a field, or 0 where it has none. One of more digits
than Python reads is refused.
"""

from __future__ import annotations

import argparse
import itertools
import re
from pathlib import Path

from belt import decoded, findings, shard, workflow_command

EXIT_RED = 1
COVERS = ("whole", "shard")
_LEADING = re.compile(r"\s*([-+]?[0-9]+)")


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    directory: str
    language: str


def number(field: str) -> int:
    """Read a field as awk did: its leading integer, else 0.

    Returns:
        The integer.

    Raises:
        decoded.UndecodableError: it has more digits than Python reads.

    """
    found = _LEADING.match(field)
    try:
        return int(found.group(1)) if found else 0
    except ValueError as err:
        raise decoded.UndecodableError(str(err)) from None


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
    text = "".join(decoded.text_file(p) for p in files).rstrip("\n")
    if not text:
        return []
    return sorted(text.split("\n"), key=shard_order)


def named(field: str) -> tuple[int, int] | None:
    """Read the shard a row's first field names, by the one reader (#2199).

    Returns:
        (k, n); None where it names none, or in digits Python does not read.

    """
    try:
        return shard.parse(field)
    except findings.RefusedError, ValueError:
        return None


class Tally:
    """What the shards' rows add up to, and every refusal on the way."""

    def __init__(self, language: str) -> None:
        """Start an empty tally for one language."""
        self.language = language
        self.refusals: list[str] = []
        # The n of the first row that names a shard, which every row must
        # state; 0 until there is one.
        self.n = 0
        self.seen: set[int] = set()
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
        name = named(shard_of)
        if name is None:
            self.refusals.append(
                f'a row names no shard: "{shard_of}" (k/n, 1 <= k <= n)'
            )
            return
        k, n = name
        self.n = self.n or n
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
            for k in range(1, self.n + 1)
            if k not in self.seen
        )

    def totals(self) -> str:
        """Word the one answer, printed when green and the finding when red.

        Returns:
            The totals across the shards.

        """
        return (
            f"across {self.n} shards: {self.mutants} mutants,"
            f" {self.killed} killed, {self.survived} survived,"
            f" {self.excluded} excluded"
        )


def verdict(tally: Tally) -> int:
    """Say the totals, or what is red as findings.

    A refusal leaves the population unknown, so what only the whole
    population can say (not adopted, no mutant, the totals) is said
    only past none.

    Returns:
        0 when green or not adopted, else 1.

    """
    lang = tally.language
    label = f"{findings.task_name()}: {lang}"
    if tally.refusals:
        for refusal in tally.refusals:
            findings.finding(lang, refusal)
        return EXIT_RED
    if not any(tally.adopted):
        workflow_command.say(f"{label}: not adopted, skipped in all {tally.n} shards")
        return 0
    if not tally.mutants:
        findings.finding(
            lang, f"no shard mutated anything — across {tally.n} shards, 0 mutants"
        )
        return EXIT_RED
    if tally.survived:
        findings.finding(lang, tally.totals())
        return EXIT_RED
    workflow_command.say(f"{label}: {tally.totals()}")
    return 0


def main(argv: list[str]) -> int:
    """Total one language's shards.

    Returns:
        0 when every shard reported and nothing survived, or when every
        shard skipped; 1 on any refusal or survivor.

    Raises:
        findings.RefusedError: no shard reported a summary.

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
    lang = args.language
    found = rows(Path(args.directory), lang)
    if not found:
        raise findings.RefusedError(
            "no shard reported a summary — every shard died before its last line",
            subject=lang,
        )
    tally = Tally(lang)
    for row in found:
        tally.add(row)
    tally.close()
    return verdict(tally)
