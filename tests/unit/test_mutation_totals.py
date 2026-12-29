"""Table tests for belt/mutation_totals.py, the one answer across shards.

Each language's shard matrix in repo-mutants.yml uploads each shard's
counts as its own artifact, so that language's totals job sees one
subdirectory per shard holding `<language>.tsv`, in the shape each
language's leg writes, and calls `belt mutation-totals` with its
language. Each row plants that tree, calls the command in process and
asserts the exact lines and exit status.
"""

import shutil
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher, mutation_totals
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

LABEL = "mutation-totals: rust"


class Totals:
    """Plant per-shard summaries and total them."""

    def __init__(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Make an empty download directory."""
        self.dir = tmp_path / "summaries"
        self.dir.mkdir()
        self.capsys = capsys
        self.out: list[str] = []
        self.err: list[str] = []

    def shard(self, k: int, row: str, lang: str = "rust") -> None:
        """Plant one shard's artifact the way download-artifact lays it out."""
        sub = self.dir / f"mutants-summary-{k}"
        sub.mkdir(exist_ok=True)
        (sub / f"{lang}.tsv").write_text(row + "\n")

    def run_totals(self, lang: str = "rust") -> int:
        """Run the command over the planted directory, keeping what it printed.

        Returns:
            The command's status.

        """
        status = launcher.ended(lambda: mutation_totals.main([str(self.dir), lang]))
        out, err = self.capsys.readouterr()
        self.out, self.err = out.splitlines(), err.splitlines()
        return status


@pytest.fixture
def totals(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> Totals:
    """Give each row its own Totals, run as the task, recording nothing.

    Returns:
        The row's Totals.

    """
    as_task("mutation-totals")
    return Totals(tmp_path, capsys)


def test_four_clean_shards_one_empty(totals: Totals) -> None:
    """Counts summed, excluded taken once, an empty shard counts as zero."""
    totals.shard(1, "1/4\t3\t3\t0\t2\twhole")
    totals.shard(2, "2/4\t3\t3\t0\t2\twhole")
    totals.shard(3, "3/4\t3\t3\t0\t2\twhole")
    totals.shard(4, "4/4\t0\t0\t0\t2\twhole")
    assert totals.run_totals() == 0, totals.err
    want = [f"{LABEL}: across 4 shards: 9 mutants, 9 killed, 0 survived, 2 excluded"]
    assert totals.out == want
    assert not totals.err


def test_a_survivor_in_one_shard_reds_the_total(totals: Totals) -> None:
    """Any survivor anywhere is red, and the totals are the one finding (#2865)."""
    for k in range(1, 4):
        totals.shard(k, f"{k}/4\t3\t3\t0\t0\twhole")
    totals.shard(4, "4/4\t3\t2\t1\t0\twhole")
    assert totals.run_totals() == 1
    want = [f"{LABEL}: across 4 shards: 12 mutants, 11 killed, 1 survived, 0 excluded"]
    assert totals.err == want
    assert not totals.out


@pytest.mark.parametrize("missing", [1, 3, 4])
def test_missing_shard_is_red_by_name(totals: Totals, missing: int) -> None:
    """A shard that died writes nothing; its absence is named, n's too (#2199)."""
    for k in range(1, 5):
        if k != missing:
            totals.shard(k, f"{k}/4\t3\t3\t0\t0\twhole")
    assert totals.run_totals() == 1
    want = [f"{LABEL}: shard {missing}/4 reported nothing — it died or judged nothing"]
    assert totals.err == want
    assert not totals.out


def test_a_survivor_beside_a_missing_shard_states_no_totals(totals: Totals) -> None:
    """The population is unknown, so the refusal is the one finding (#2865)."""
    totals.shard(1, "1/2\t3\t2\t1\t0\twhole")
    assert totals.run_totals() == 1
    want = [f"{LABEL}: shard 2/2 reported nothing — it died or judged nothing"]
    assert totals.err == want
    assert not totals.out


def test_unadopted_everywhere_is_skipped(totals: Totals) -> None:
    """Every shard skipped: one skip line, green."""
    for k in range(1, 5):
        totals.shard(k, f"{k}/4\tskipped")
    assert totals.run_totals() == 0, totals.err
    assert totals.out == [f"{LABEL}: not adopted, skipped in all 4 shards"]


def test_some_skipped_and_some_judged_is_red(totals: Totals) -> None:
    """Shards disagree about adoption: the leg cannot be both."""
    totals.shard(1, "1/2\tskipped")
    totals.shard(2, "2/2\t3\t3\t0\t0\twhole")
    assert totals.run_totals() == 1
    assert totals.err == [f"{LABEL}: some shards skipped and some judged"]
    assert not totals.out


def test_shards_disagreeing_about_n_is_red(totals: Totals) -> None:
    """Two shard counts are two matrices: the first row's n is the one."""
    totals.shard(1, "1/2\t3\t3\t0\t0\twhole")
    totals.shard(2, "2/3\t3\t3\t0\t0\twhole")
    assert totals.run_totals() == 1
    assert totals.err == [
        f"{LABEL}: shards disagree about n (2, 3)",
        f"{LABEL}: shard 2/2 reported nothing — it died or judged nothing",
    ]


def test_a_first_row_with_no_n_leaves_its_shard_missing(totals: Totals) -> None:
    """The n is the first a shard's name states, and shard 1 of it is owed."""
    totals.shard(1, "1\t3\t3\t0\t0\twhole")
    totals.shard(2, "2/2\t3\t3\t0\t0\twhole")
    assert totals.run_totals() == 1
    assert totals.err == [
        f'{LABEL}: a row names no shard: "1" (k/n, 1 <= k <= n)',
        f"{LABEL}: shard 1/2 reported nothing — it died or judged nothing",
    ]


def test_a_shard_reported_twice_is_red(totals: Totals) -> None:
    """Two artifacts claiming one shard: the second is named, the first counts."""
    totals.shard(1, "1/2\t3\t3\t0\t0\twhole")
    totals.shard(2, "2/2\t3\t3\t0\t0\twhole")
    totals.shard(3, "2/2\t3\t3\t0\t0\twhole")
    assert totals.run_totals() == 1
    assert totals.err == [f"{LABEL}: shard 2/2 reported twice"]


def test_every_refusal_is_named_in_row_order(totals: Totals) -> None:
    """Refusals do not stop at the first: each is its own finding."""
    totals.shard(1, "1/3\t3\t3\t0\t1\twhole")
    totals.shard(2, "2/3\t3\t3\t0\t2\twhole")
    assert totals.run_totals() == 1
    assert totals.err == [
        f"{LABEL}: shards disagree about excluded (1, 2)",
        f"{LABEL}: shard 3/3 reported nothing — it died or judged nothing",
    ]


def test_whole_shards_disagreeing_about_excluded_is_red(totals: Totals) -> None:
    """A `whole` row reports the population's figure; the rows must agree."""
    totals.shard(1, "1/2\t3\t3\t0\t1\twhole")
    totals.shard(2, "2/2\t3\t3\t0\t2\twhole")
    assert totals.run_totals() == 1
    assert totals.err == [f"{LABEL}: shards disagree about excluded (1, 2)"]


def test_a_first_whole_row_with_no_excluded_count_disagrees(totals: Totals) -> None:
    """An empty count is a count: the next row's must match it."""
    totals.shard(1, "1/2\t3\t3\t0\t\twhole")
    totals.shard(2, "2/2\t3\t3\t0\t2\twhole")
    assert totals.run_totals() == 1
    assert totals.err == [f"{LABEL}: shards disagree about excluded (, 2)"]


def test_shard_rows_sum_their_excluded_counts(totals: Totals) -> None:
    """A `shard` row counts its own files' exclusions: summed (#2153)."""
    totals.shard(1, "1/3\t4\t3\t0\t1\tshard", lang="typescript")
    totals.shard(2, "2/3\t2\t2\t0\t2\tshard", lang="typescript")
    totals.shard(3, "3/3\t0\t0\t0\t0\tshard", lang="typescript")
    assert totals.run_totals("typescript") == 0, totals.err
    want = [
        (
            "mutation-totals: typescript: across 3 shards:"
            " 6 mutants, 5 killed, 0 survived, 3 excluded"
        )
    ]
    assert totals.out == want


def test_a_lone_shard_rows_excluded_count_is_read_as_a_number(
    totals: Totals,
) -> None:
    """The first `shard` row starts the sum, read as awk read it (#2153)."""
    totals.shard(1, "1/1\t4\t4\t0\t03 files\tshard", lang="typescript")
    assert totals.run_totals("typescript") == 0, totals.err
    want = [
        (
            "mutation-totals: typescript: across 1 shards:"
            " 4 mutants, 4 killed, 0 survived, 3 excluded"
        )
    ]
    assert totals.out == want


def test_whole_and_shard_rows_mixed_is_red(totals: Totals) -> None:
    """Rows that disagree about what excluded covers cannot be totalled."""
    totals.shard(1, "1/2\t3\t3\t0\t1\twhole")
    totals.shard(2, "2/2\t3\t3\t0\t1\tshard")
    assert totals.run_totals() == 1
    want = [f"{LABEL}: shards disagree about what excluded covers (whole, shard)"]
    assert totals.err == want


@pytest.mark.parametrize(
    "covers",
    [
        pytest.param("whole ", id="a trailing blank"),
        pytest.param("wholeX", id="a trailing letter"),
    ],
)
def test_the_last_field_is_read_as_written(totals: Totals, covers: str) -> None:
    """Only the file's closing newlines go; the coverage column is exact."""
    totals.shard(1, f"1/1\t3\t3\t0\t1\t{covers}")
    assert totals.run_totals() == 1
    want = [
        (
            f'{LABEL}: shard 1/1 says its excluded count covers "{covers}",'
            " not whole or shard"
        )
    ]
    assert totals.err == want


def test_a_row_with_no_coverage_column_is_red(totals: Totals) -> None:
    """A five-column row says nothing about its excluded count: red."""
    totals.shard(1, "1/1\t3\t3\t0\t1")
    assert totals.run_totals() == 1
    want = [f'{LABEL}: shard 1/1 says its excluded count covers "", not whole or shard']
    assert totals.err == want


def test_no_mutant_in_any_shard_is_red(totals: Totals) -> None:
    """Each shard may hold none; the whole population may not."""
    totals.shard(1, "1/2\t0\t0\t0\t0\tshard", lang="typescript")
    totals.shard(2, "2/2\t0\t0\t0\t0\tshard", lang="typescript")
    assert totals.run_totals("typescript") == 1
    want = [
        (
            "mutation-totals: typescript: no shard mutated anything"
            " — across 2 shards, 0 mutants"
        )
    ]
    assert not totals.out
    assert totals.err == want


def test_no_summary_at_all_is_red(totals: Totals) -> None:
    """Nothing downloaded: every shard died, never a clean zero."""
    assert totals.run_totals() == 1
    want = [
        (
            f"{LABEL}: no shard reported a summary"
            " — every shard died before its last line"
        )
    ]
    assert totals.err == want


def test_empty_summaries_are_no_summary(totals: Totals) -> None:
    """A file holding only blank lines is no row: the same named red."""
    totals.shard(1, "\n")
    assert totals.run_totals() == 1
    want = [
        (
            f"{LABEL}: no shard reported a summary"
            " — every shard died before its last line"
        )
    ]
    assert totals.err == want


def test_missing_directory_is_named_not_mute(totals: Totals) -> None:
    """No artifact means no directory: the same named red, not a crash."""
    shutil.rmtree(totals.dir)
    assert totals.run_totals() == 1
    want = [
        (
            f"{LABEL}: no shard reported a summary"
            " — every shard died before its last line"
        )
    ]
    assert totals.err == want


def test_only_the_named_language_is_totalled(totals: Totals) -> None:
    """One language per call: another leg's files are not read."""
    for k in range(1, 3):
        totals.shard(k, f"{k}/2\t2\t2\t0\t0\twhole")
        totals.shard(k, f"{k}/2\t5\t1\t4\t0\twhole", lang="go")
    assert totals.run_totals() == 0, totals.err
    want = [f"{LABEL}: across 2 shards: 4 mutants, 4 killed, 0 survived, 0 excluded"]
    assert totals.out == want
    assert totals.run_totals("go") == 1
    want = [
        (
            "mutation-totals: go: across 2 shards:"
            " 10 mutants, 2 killed, 8 survived, 0 excluded"
        ),
    ]
    assert totals.err == want


def test_rows_are_read_in_shard_order(totals: Totals) -> None:
    """Shard 10 sorts after shard 9, by number: refusals come in that order."""
    for k in range(1, 4):
        totals.shard(k, f"{k}/3\t1\t1\t0\t0\twhole")
    totals.shard(9, "9/11\t1\t1\t0\t0\twhole")
    totals.shard(10, "10/12\t1\t1\t0\t0\twhole")
    assert totals.run_totals() == 1
    assert totals.err == [
        f"{LABEL}: shards disagree about n (3, 11)",
        f"{LABEL}: shards disagree about n (3, 12)",
    ]


def test_a_field_with_no_number_reads_as_zero(totals: Totals) -> None:
    """A count read as awk read it: its leading integer, else 0."""
    totals.shard(1, "1/1\t4x\tnone\t0\t0\twhole")
    assert totals.run_totals() == 0, totals.err
    want = [f"{LABEL}: across 1 shards: 4 mutants, 0 killed, 0 survived, 0 excluded"]
    assert totals.out == want


@pytest.mark.parametrize("name", ["whole", "1", "9/1", "0/1", "1/", "1/2/2", ""])
def test_a_row_that_names_no_shard_is_red(totals: Totals, name: str) -> None:
    """Alone, or beside the whole population: a refusal, and no totals (#3660)."""
    want = [f'{LABEL}: a row names no shard: "{name}" (k/n, 1 <= k <= n)']
    totals.shard(2, f"{name}\t3\t3\t0\t0\twhole")
    assert totals.run_totals() == 1
    assert (totals.err, totals.out) == (want, [])
    totals.shard(1, "1/1\t5\t5\t0\t0\twhole")
    assert totals.run_totals() == 1
    assert (totals.err, totals.out) == (want, [])


def test_a_shard_python_does_not_read_is_none(totals: Totals) -> None:
    """More digits than the interpreter takes, after the slash (#3660)."""
    name = f"1/{'1' * 5000}"
    totals.shard(1, f"{name}\t3\t3\t0\t0\twhole")
    assert totals.run_totals() == 1
    want = [f'{LABEL}: a row names no shard: "{name}" (k/n, 1 <= k <= n)']
    assert (totals.err, totals.out) == (want, [])


def test_a_number_python_does_not_read_is_refused(totals: Totals) -> None:
    """More digits than the interpreter takes: a finding, in its words (#3660)."""
    totals.shard(1, f"1/1\t{'1' * 5000}\t0\t0\t0\twhole")
    assert totals.run_totals() == 1
    (said,) = totals.err
    assert said.startswith("mutation-totals: Exceeds the limit (4300 digits)")
    assert not totals.out


def test_a_digit_awk_does_not_read_is_no_number(totals: Totals) -> None:
    """An Arabic-Indic three: awk's digits are ASCII's (#3660)."""
    totals.shard(1, "1/1\t4\t4\t\u0663\t0\twhole")
    assert totals.run_totals() == 0, totals.err


def test_a_workflow_step_records_under_the_command(
    totals: Totals, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step names no task: the launcher's argv[0], the command, is it (#2865)."""
    monkeypatch.delenv("MISE_TASK_NAME")
    monkeypatch.setattr(sys, "argv", ["mutation-totals", str(totals.dir), "rust"])
    totals.shard(1, "1/1\t3\t2\t1\t0\twhole")
    assert totals.run_totals() == 1
    want = [
        (
            "mutation-totals: rust: across 1 shards:"
            " 3 mutants, 2 killed, 1 survived, 0 excluded"
        )
    ]
    assert totals.err == want


def test_language_is_required(totals: Totals) -> None:
    """No language named: refused, never a total of everything."""
    with pytest.raises(SystemExit) as refused:
        mutation_totals.main([str(totals.dir)])
    assert refused.value.code == support.USAGE
    assert "<language>" in totals.capsys.readouterr().err
