"""The Python mutation leg, called in process with mutmut stood in (#2177, #2698).

The leg's own decisions, each row asserting its exact words: a pragma
with no reason or a region form red before anything runs, every
refusal said at once with the missing pytest after them, a malformed
shard, a configuration that does not parse or names nothing to
mutate, the first step's files or its skip, a shard that holds no
module or no mutant, a run that failed, a run whose list names no
mutant, and the findings, survivors' diffs and counts of a red shard.
What the gate judges of a change: this shard's share of the touched
functions (#3089), and the runners its plan is told.
How the leg starts mutmut: `python -m mutmut` in the pytest environment, with no `-c` of
its own and nothing on its path, and `PYTEST_ADDOPTS` ending with the
belt's `-c` after a caller's value; only the list's output read; a
stale copy removed and nothing written into the copy. The verdict and
the readers of mutmut's names.
The rows that run the real mutmut are tests/repo/test_mutants_python.py's.
"""

import os
import shlex
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    findings,
    launcher,
    mutants_python,
    pytest_env,
    pytest_run,
    shard,
)
from belt.skipped import Skip
from belt.tree import MISE
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

NO_SECTION = Skip("no mutmut configuration tracked (setup.cfg [mutmut])")
# The pytest environment's interpreter, which every mutmut run is given.
VENV = str(MISE / "pytest" / ".venv" / "bin" / "python")


def stand_in(
    monkeypatch: pytest.MonkeyPatch, status: int, text: str
) -> list[tuple[str, list[str]]]:
    """Stand a finished mutmut in: its run's status and its list.

    Returns:
        Each run's interpreter and modules, as the leg makes them.

    """
    ran: list[tuple[str, list[str]]] = []

    def mutate(venv: str, modules: list[str]) -> int:
        ran.append((venv, modules))
        return status

    def listing(venv: str) -> str:
        assert venv == VENV
        return text

    monkeypatch.setattr(mutants_python, "mutate", mutate)
    monkeypatch.setattr(mutants_python, "listing", listing)
    return ran


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            (
                "# pragma: no mutate",
                "# pragma: no mutate with no reason — write it after ' -- '",
            ),
            id="no reason",
        ),
        pytest.param(
            (
                "# pragma: no mutate block -- a reason",
                (
                    "# pragma: no mutate block — only the line form exists;"
                    " mark each line, with its reason"
                ),
            ),
            id="block",
        ),
        pytest.param(
            (
                "# pragma: no mutate start",
                (
                    "# pragma: no mutate start — only the line form exists;"
                    " mark each line, with its reason"
                ),
            ),
            id="start",
        ),
        pytest.param(
            (
                "# pragma: no mutate end",
                (
                    "# pragma: no mutate end — only the line form exists;"
                    " mark each line, with its reason"
                ),
            ),
            id="end",
        ),
        pytest.param(
            (
                "# pragma: no mutate: start, a context",
                (
                    "# pragma: no mutate start — only the line form exists;"
                    " mark each line, with its reason"
                ),
            ),
            id="a context",
        ),
    ],
)
def test_a_pragma_that_is_not_the_reasoned_line_form_is_red(
    row: tuple[str, str],
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Before anything runs: the site, and why."""
    comment, message = row
    source = support.CALC.replace(
        "    return a + b\n", f"    return a + b  {comment}\n"
    )
    mutants_leg(
        support.package_tree(tmp_path, "calc", source, support.CALC_TESTS, track=track)
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == 1
    assert err == (
        f"audit:mutants: pkg/calc.py:6: {message}\n"
        "  an exclusion records a mutant the suite cannot kill; say why at the site\n"
        "audit:mutants: python: a pragma above is refused; nothing was mutated\n"
    )


def test_a_refused_pragma_and_a_tracked_copy_are_both_said(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every refusal before anything runs, in one run (#2500)."""
    (tmp_path / "mutants").mkdir()
    (tmp_path / "mutants" / "stale.txt").write_text("a copy\n")
    source = support.CALC.replace(
        "    return a + b\n", "    return a + b  # pragma: no mutate\n"
    )
    mutants_leg(
        support.package_tree(tmp_path, "calc", source, support.CALC_TESTS, track=track)
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == 1
    assert err.endswith(
        "audit:mutants: python: a pragma above is refused; nothing was mutated\n"
        "audit:mutants: python: mutants/ is tracked; mutmut writes its copy there\n"
    )


def test_the_refusals_are_raised_as_one_group_named_for_the_leg(
    tmp_path: Path, mutants_leg: support.Enter, track: support.Track
) -> None:
    """`belt mutants` reads each refusal out of the group (#2706)."""
    (tmp_path / "mutants").mkdir()
    (tmp_path / "mutants" / "stale.txt").write_text("a copy\n")
    mutants_leg(
        support.package_tree(
            tmp_path, "calc", support.CALC, support.CALC_TESTS, track=track
        )
    )
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        mutants_python.prepare()
    group = raised.value
    assert group.message == "audit:mutants: python"
    assert [str(refusal) for refusal in group.exceptions] == [
        "mutants/ is tracked; mutmut writes its copy there"
    ]


def test_a_refusal_and_a_missing_pytest_are_both_said(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A refused tree still says the tool it lacks (#2500)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "mutants").mkdir()
    (repo / "mutants" / "stale.txt").write_text("a copy\n")
    mutants_leg(
        support.package_tree(
            repo, "calc", support.CALC, support.CALC_TESTS, track=track
        )
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(support.tool("git"))
    monkeypatch.setenv("PATH", str(bin_dir))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == 1
    assert err == (
        "audit:mutants: python: mutants/ is tracked; mutmut writes its copy there\n"
        "audit:mutants: python: python3 missing — the pytest environment is"
        " built on the belt's python pin; run: mise install\n"
    )


def test_a_clean_run_that_lists_no_mutant_is_red(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Mutmut exits 0 and lists nothing: red by its own finding.

    Real mutmut refuses a run with no mutant, so the run is stood in.
    """
    stand_in(monkeypatch, 0, "")
    mutants_leg(support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == 1
    assert err == "audit:mutants: python: mutmut generated no mutant\n"


@pytest.mark.parametrize("shard", ["0/2", "3/2", "x"])
def test_a_malformed_shard_is_red_with_the_readers_message(
    shard: str,
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """0/n, k past n, not k/n: refused by belt/shard.py, nothing run."""
    mutants_leg(
        support.package_tree(
            tmp_path / "repo", "calc", support.CALC, support.CALC_TESTS, track=track
        ),
        shard,
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (2, "")
    assert err == (
        f"audit:mutants: python: MUTANTS_SHARD='{shard}'"
        " is not a shard (k/n, 1 <= k <= n)\n"
    )
    assert not (tmp_path / "repo" / "mutants").exists()


def test_a_shard_that_does_not_read_raises_as_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusal is raised whole: the leg its subject, a usage error's status."""
    monkeypatch.setenv("MUTANTS_SHARD", "first")
    with pytest.raises(findings.RefusedError) as raised:
        mutants_python.main([])
    refused = raised.value
    assert (refused.subject, refused.status) == ("python", 2)
    assert str(refused) == "MUTANTS_SHARD='first' is not a shard (k/n, 1 <= k <= n)"


def test_a_shard_refusals_detail_is_carried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reader's own lines are kept when the leg names itself."""

    def refuse(raw: str, variable: str) -> tuple[int, int] | None:
        raise findings.RefusedError(f"{variable}={raw!r}", ["why", "remedy"])

    monkeypatch.setenv("MUTANTS_SHARD", "first")
    monkeypatch.setattr(shard, "parse", refuse)
    with pytest.raises(findings.RefusedError) as raised:
        mutants_python.main([])
    assert raised.value.detail == ("why", "remedy")


def test_no_configuration_skips_clean_by_name(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    flushed: Callable[[], support.Flushed],
) -> None:
    """No [mutmut] tracked: 0, the skip named, and a skipped row for the totals."""
    root = support.package_tree(
        tmp_path / "repo",
        "calc",
        support.CALC,
        support.CALC_TESTS,
        setup="",
        track=track,
    )
    mutants_leg(root, "1/2")
    out = flushed()
    status = launcher.ended(lambda: mutants_python.main([]))
    assert status == 0
    line = (
        "audit:mutants: python: no mutmut configuration tracked"
        " (setup.cfg [mutmut]), skipped\n"
    )
    assert (out.at, out.getvalue()) == ([line], line)
    assert (tmp_path / "summary" / "python.tsv").read_text() == "1/2\tskipped\n"


@pytest.mark.parametrize(
    ("setup", "want"),
    [
        pytest.param(
            support.MUTMUT_SETUP,
            ["pkg/__init__.py", "pkg/calc.py"],
            id="a mutmut section",
        ),
        pytest.param("[metadata]\nname = x\n", NO_SECTION, id="another section"),
        pytest.param("", NO_SECTION, id="no setup.cfg"),
    ],
)
def test_the_adopted_files_or_the_skip(
    setup: str,
    want: list[str] | Skip,
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
) -> None:
    """The first step (#2895): the files the section mutates, or its skip."""
    mutants_leg(
        support.package_tree(
            tmp_path, "calc", support.CALC, support.CALC_TESTS, setup=setup, track=track
        )
    )
    assert mutants_python.adoption() == want


@pytest.mark.parametrize(
    ("name", "where"),
    [
        ("belt.decoded.x_load_json__mutmut_3", ("belt.decoded", "load_json")),
        ("belt.findings.xǁReportǁadd__mutmut_1", ("belt.findings", "Report.add")),
        ("belt.tracked.x__where__mutmut_2", ("belt.tracked", "_where")),
        ("belt.m.xǁXmlǁ__init____mutmut_1", ("belt.m", "Xml.__init__")),
        ("not a mutant", ("not a mutant", "")),
    ],
)
def test_a_mutants_name_reads_as_its_module_and_function(
    name: str, where: tuple[str, str]
) -> None:
    """Mutmut's mangled names, read back: a leading underscore is the name's."""
    assert mutants_python.function_of(name) == where


def test_a_modules_pattern_reaches_none_of_a_submodules_mutants() -> None:
    """`belt.release.x*` is release's own; belt.release.matrix's are not in it."""
    assert mutants_python.patterns(["belt.release", "belt.release.matrix"]) == [
        "belt.release.x*",
        "belt.release.matrix.x*",
    ]


@pytest.mark.parametrize(
    ("unit", "want"),
    [
        ("pkg.a:one", "pkg.a.x_one__mutmut_*"),
        ("pkg.a:_one", "pkg.a.x__one__mutmut_*"),
        ("pkg.a:Box.size", "pkg.a.xǁBoxǁsize__mutmut_*"),
        ("pkg.a:Box.__init__", "pkg.a.xǁBoxǁ__init____mutmut_*"),
    ],
)
def test_a_functions_pattern_is_mutmuts_name_for_it(unit: str, want: str) -> None:
    """The name mutmut mangles, up to the mutant's number, and no other's."""
    assert mutants_python.pattern(unit) == want


def test_a_functions_mutants_are_kept_and_no_other_functions() -> None:
    """The exact module and function, a method's class in its name."""
    every = {
        "pkg.a.x_one__mutmut_1": "killed",
        "pkg.a.x_one_more__mutmut_1": "killed",
        "pkg.a.xǁBoxǁone__mutmut_1": "survived",
        "pkg.a.xǁBoxǁsize__mutmut_1": "killed",
        "pkg.b.x_one__mutmut_1": "killed",
    }
    assert mutants_python.results(every, ["pkg.a:one", "pkg.a:Box.one"]) == {
        "pkg.a.x_one__mutmut_1": "killed",
        "pkg.a.xǁBoxǁone__mutmut_1": "survived",
    }


def test_a_setup_cfg_that_does_not_parse_is_red_by_name(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The file named, then configparser's own words."""
    setup = "[mutmut]\n[mutmut]\n"
    mutants_leg(
        support.package_tree(
            tmp_path, "calc", support.CALC, support.CALC_TESTS, setup=setup, track=track
        )
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == (
        "audit:mutants: python: setup.cfg does not parse: While reading from"
        " '<string>' [line  2]: section 'mutmut' already exists\n"
    )


def test_a_section_naming_no_source_paths_is_red(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing to mutate is refused by name, never a run of nothing."""
    setup = "[mutmut]\npytest_add_cli_args_test_selection = tests/\n"
    mutants_leg(
        support.package_tree(
            tmp_path, "calc", support.CALC, support.CALC_TESTS, setup=setup, track=track
        )
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    assert (status, capfd.readouterr()) == (
        1,
        ("", "audit:mutants: python: setup.cfg [mutmut] names no source_paths\n"),
    )


def test_an_adopted_tree_with_no_pytest_is_red_by_name(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing refused, and no pytest to run mutmut under: its remedy."""
    repo = tmp_path / "repo"
    repo.mkdir()
    mutants_leg(
        support.package_tree(
            repo, "calc", support.CALC, support.CALC_TESTS, track=track
        )
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(support.tool("git"))
    monkeypatch.setenv("PATH", str(bin_dir))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == (
        "audit:mutants: python: python3 missing — the pytest environment is"
        " built on the belt's python pin; run: mise install\n"
    )


def test_a_shard_that_holds_no_module_is_green_by_name(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """pkg, pkg.__main__ and pkg.chain: 4/4 holds none, and nothing runs."""
    mutants_leg(
        support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track), "4/4"
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    assert (status, capfd.readouterr()) == (
        0,
        ("audit:mutants: python: shard 4/4 holds none of the 3 module(s)\n", ""),
    )
    tsv = (tmp_path / "summary" / "python.tsv").read_text()
    assert tsv == "4/4\t0\t0\t0\t0\tshard\n"
    assert not (tmp_path / "repo" / "mutants").exists()


def test_mutmut_runs_the_shards_modules_alone(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """2/2 of pkg, pkg.add and pkg.sub runs pkg.add's mutants alone."""
    ran = stand_in(monkeypatch, 0, "    pkg.add.x_add__mutmut_1: killed\n")
    root = support.package_tree(
        tmp_path / "repo", "add", support.ADD, support.SHARED_TESTS, track=track
    )
    (root / "pkg" / "sub.py").write_text(support.SUB)
    track(root)
    mutants_leg(root, "2/2")
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert ran == [(VENV, ["pkg.add"])]
    assert out == "audit:mutants: python: 1 mutant(s), 1 killed, shard 2/2\n"


def test_with_no_shard_named_every_module_runs_as_1_of_1(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """MUTANTS_SHARD unset: one shard, holding pkg, pkg.__main__ and pkg.chain."""
    ran = stand_in(monkeypatch, 0, "    pkg.chain.x_total__mutmut_1: killed\n")
    mutants_leg(support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track))
    status = launcher.ended(lambda: mutants_python.main([]))
    assert (status, capfd.readouterr()) == (
        0,
        ("audit:mutants: python: 1 mutant(s), 1 killed, shard 1/1\n", ""),
    )
    assert ran == [(VENV, ["pkg", "pkg.__main__", "pkg.chain"])]


def test_a_shard_whose_modules_hold_no_mutant_is_green_whatever_the_exit(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """1/3 holds `pkg`; the list names pkg.chain's one mutant alone (#2405).

    mutmut exits 1 when no mutant matches its patterns.
    """
    stand_in(monkeypatch, 1, "    pkg.chain.x_total__mutmut_1: not checked\n")
    mutants_leg(
        support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track), "1/3"
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    assert (status, capfd.readouterr()) == (
        0,
        ("audit:mutants: python: shard 1/3 holds none of the 1 mutant(s)\n", ""),
    )
    tsv = (tmp_path / "summary" / "python.tsv").read_text()
    assert tsv == "1/3\t0\t0\t0\t0\tshard\n"


def test_a_failed_run_that_lists_the_shards_mutants_is_red_by_its_exit(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The run's status is said, and no count is written for the totals."""
    stand_in(monkeypatch, 3, "    pkg.chain.x_total__mutmut_1: not checked\n")
    mutants_leg(
        support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track), "3/3"
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    assert (status, capfd.readouterr()) == (
        1,
        ("", "audit:mutants: python: mutmut run exited 3; see above\n"),
    )
    assert not (tmp_path / "summary" / "python.tsv").exists()


# A finished mutmut as an interpreter: the run is green, the list is the
# file `results` beside it, and a mutant's diff the file of its name; one
# with no such file is refused, as mutmut refuses a mutant it cannot find.
# Each command is logged, a run's patterns aside.
MUTMUT = """#!/bin/sh
here="${0%/*}"
printf '%s\\n' "$3 $4" >> "$here/log"
case "$3" in
results) cat "$here/results" ;;
show)
    if [ ! -f "$here/$4" ]; then
        echo "Could not find mutant $4" >&2
        exit 1
    fi
    cat "$here/$4"
    ;;
esac
"""
# A mutant of `total` as mutmut 3.10.0's `show` lays one out.
DIFF = """# {name}: survived
--- pkg/chain.py
+++ pkg/chain.py
@@ -1,3 +1,3 @@
 def total(a: int, b: int) -> int:
     \"\"\"Add.\"\"\"
-    return a + b
+    return a - b
"""


@pytest.fixture
def finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str, list[str]], Path]:
    """Plant a finished mutmut as the pytest environment's interpreter.

    Returns:
        A function given its list and the mutants it can show, which
        returns the log of the commands it was given.

    """

    def plant(listing: str, shown: list[str]) -> Path:
        here = tmp_path / "mutmut"
        here.mkdir()
        (here / "results").write_text(listing)
        for name in shown:
            (here / name).write_text(DIFF.format(name=name))
        python = here / "python"
        python.write_text(MUTMUT)
        python.chmod(0o755)

        def interpreter(*, subject: str) -> str:
            assert subject == "python"
            return str(python)

        monkeypatch.setattr(pytest_env, "python", interpreter)
        return here / "log"

    return plant


def test_a_red_shard_names_its_mutants_and_writes_its_counts(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    finished: Callable[[str, list[str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every refused outcome a finding; a survivor's diff under its own (#3067).

    A timeout is killed. Only the survivor is shown.
    """
    survivor = "pkg.chain.x_total__mutmut_3"
    log = finished(
        "    pkg.chain.x_total__mutmut_1: killed\n"
        "    pkg.chain.x_total__mutmut_2: timeout\n"
        f"    {survivor}: survived\n"
        "    pkg.chain.x_untested__mutmut_1: no tests\n"
        "    pkg.chain.x_untested__mutmut_2: no tests\n",
        [survivor],
    )
    mutants_leg(
        support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track), "3/3"
    )
    # The leg's own status: `belt mutants` reads it in process.
    status = mutants_python.main([])
    out, err = capfd.readouterr()
    assert status == 1
    assert err == (
        "audit:mutants: pkg.chain.total: 1 mutant(s) survived\n"
        "  pkg.chain.x_total__mutmut_3\n"
        "# pkg.chain.x_total__mutmut_3: survived\n"
        "--- pkg/chain.py\n"
        "+++ pkg/chain.py\n"
        "@@ -1,3 +1,3 @@\n"
        " def total(a: int, b: int) -> int:\n"
        '     """Add."""\n'
        "-    return a + b\n"
        "+    return a - b\n"
        "audit:mutants: 2 mutant(s) no tests: no test reaches them in process\n"
        "  pkg.chain.x_untested__mutmut_1\n"
        "  pkg.chain.x_untested__mutmut_2\n"
    )
    assert out == "audit:mutants: python: 5 mutant(s), 2 killed, shard 3/3\n"
    tsv = (tmp_path / "summary" / "python.tsv").read_text()
    assert tsv == "3/3\t5\t2\t3\t0\tshard\n"
    assert log.read_text() == f"run pkg.chain.x*\nresults --all\nshow {survivor}\n"


def test_a_shard_with_no_survivor_starts_no_show(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    finished: Callable[[str, list[str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Red by a mutant no test reaches: its name, and mutmut asked for no diff."""
    log = finished("    pkg.chain.x_untested__mutmut_1: no tests\n", [])
    mutants_leg(
        support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track), "3/3"
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    assert status == 1
    assert capfd.readouterr().err == (
        "audit:mutants: 1 mutant(s) no tests: no test reaches them in process\n"
        "  pkg.chain.x_untested__mutmut_1\n"
    )
    assert log.read_text() == "run pkg.chain.x*\nresults --all\n"


def test_a_diff_mutmut_cannot_show_is_refused_and_hides_no_finding(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    finished: Callable[[str, list[str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The first survivor's diff is refused by name; the second's is printed."""
    finished(
        "    pkg.chain.x_total__mutmut_1: survived\n"
        "    pkg.chain.x_total__mutmut_2: survived\n",
        ["pkg.chain.x_total__mutmut_2"],
    )
    mutants_leg(
        support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track), "3/3"
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 1
    assert err == (
        "audit:mutants: pkg.chain.total: 2 mutant(s) survived\n"
        "  pkg.chain.x_total__mutmut_1\n"
        "  pkg.chain.x_total__mutmut_2\n"
        "Could not find mutant pkg.chain.x_total__mutmut_1\n"
        "audit:mutants: python: mutmut show pkg.chain.x_total__mutmut_1"
        " exited 1; see above\n" + DIFF.format(name="pkg.chain.x_total__mutmut_2")
    )
    assert out == "audit:mutants: python: 2 mutant(s), 0 killed, shard 3/3\n"


@pytest.mark.parametrize(
    ("value", "paths"),
    [
        pytest.param("pkg/", ["pkg/"], id="one"),
        pytest.param("\npkg/\nmy lib/", ["pkg/", "my lib/"], id="a line each"),
        pytest.param("['pkg/', 'lib/']", ["['pkg/', 'lib/']"], id="a list is a path"),
    ],
)
def test_source_paths_are_read_one_a_line_as_mutmut_reads_them(
    value: str, paths: list[str]
) -> None:
    """Each line whole, blank ones dropped; no list syntax is mutmut's."""
    assert mutants_python.source_paths({"source_paths": value}) == paths


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("pkg/add.py", "pkg.add"),
        ("pkg/__init__.py", "pkg"),
        ("belt/release/__init__.py", "belt.release"),
        ("belt/release/matrix.py", "belt.release.matrix"),
    ],
)
def test_a_files_module_is_its_dotted_path(path: str, module: str) -> None:
    """A package's `__init__` is the package, at any depth."""
    assert mutants_python.module_of(path) == module


def test_every_outcome_that_is_not_a_kill_is_named() -> None:
    """A survivor by its function; any other outcome by its status."""
    judged = {
        "pkg.a.x_f__mutmut_1": "survived",
        "pkg.a.x_f__mutmut_2": "killed",
        "pkg.a.x_g__mutmut_1": "suspicious",
        "pkg.a.x_g__mutmut_2": "no tests",
    }
    assert mutants_python.verdict(judged) == [
        ("pkg.a.f", "1 mutant(s) survived", ["pkg.a.x_f__mutmut_1"]),
        (
            "",
            "1 mutant(s) no tests: no test reaches them in process",
            ["pkg.a.x_g__mutmut_2"],
        ),
        (
            "",
            "1 mutant(s) suspicious: an outcome that is not a kill",
            ["pkg.a.x_g__mutmut_1"],
        ),
    ]


def test_the_summary_directory_is_made_and_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every parent it lacks is made; one already there is written into."""
    folder = tmp_path / "a" / "b"
    monkeypatch.setenv("MUTANTS_SUMMARY_DIR", str(folder))
    mutants_python.summary("1/2", "skipped")
    mutants_python.summary("1/2", "0\t0\t0\t0\tshard")
    assert (folder / "python.tsv").read_text() == "1/2\t0\t0\t0\t0\tshard\n"


def test_mutmuts_pytest_runs_are_given_the_belts_config_and_no_path() -> None:
    """`-c` and the belt's file, where the caller has no arguments."""
    given = mutants_python.environment()
    assert "PYTHONPATH" not in given
    assert given["PYTEST_ADDOPTS"] == shlex.join(["-c", str(pytest_run.CONFIG)])


def test_pytest_addopts_ends_with_the_belt_s_config_after_the_caller_s(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The caller's value first, each word kept, then `-c` and the belt's file."""
    monkeypatch.setenv("PYTEST_ADDOPTS", "-x --tb='line one'")
    given = mutants_python.environment()
    config = shlex.quote(str(pytest_run.CONFIG))
    assert given["PYTEST_ADDOPTS"] == f"-x '--tb=line one' -c {config}"
    assert given["PATH"] == os.environ["PATH"]


@pytest.fixture
def interpreter(tmp_path: Path) -> str:
    """Plant an interpreter that says how it was started, and exits 3.

    Returns:
        Its path.

    """
    python = tmp_path / "python"
    python.write_text('#!/bin/sh\nprintf \'%s\\n\' "$*" "$PYTEST_ADDOPTS"\nexit 3\n')
    python.chmod(0o755)
    return str(python)


def test_a_run_starts_mutmut_as_a_module_and_prints_to_the_log(
    interpreter: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """`-m mutmut run` and a pattern a module, under the belt's configuration."""
    assert mutants_python.mutate(interpreter, ["pkg", "pkg.add"]) == 3
    options = shlex.join(["-c", str(pytest_run.CONFIG)])
    assert capfd.readouterr() == (f"-m mutmut run pkg.x* pkg.add.x*\n{options}\n", "")


def test_what_the_leg_said_is_flushed_before_mutmut_starts(
    interpreter: str, flushed: Callable[[], support.Flushed]
) -> None:
    """The job's log reads in order: mutmut writes to it itself."""
    out = flushed()
    print("said")
    mutants_python.mutate(interpreter, ["pkg"])
    assert out.at == ["said\n"]


def test_the_list_is_every_mutants_read_whatever_the_exit(
    interpreter: str,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`-m mutmut results --all true`, returned and never printed."""
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    said = mutants_python.listing(interpreter)
    assert said == "-m mutmut results --all true\n\n"
    assert capfd.readouterr() == ("", "")


def test_a_diff_is_asked_of_mutmut_as_a_module_and_refused_by_its_exit(
    interpreter: str,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`-m mutmut show <name>` on stderr, and its exit the refusal, raised whole."""
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    with pytest.raises(findings.RefusedError) as raised:
        mutants_python.show(interpreter, "pkg.x_add__mutmut_1")
    refused = raised.value
    assert str(refused) == "mutmut show pkg.x_add__mutmut_1 exited 3; see above"
    assert (refused.subject, refused.status) == ("python", 1)
    assert capfd.readouterr() == ("", "-m mutmut show pkg.x_add__mutmut_1\n\n")


def test_nothing_is_written_into_the_copy_and_a_stale_one_is_gone(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """When mutmut starts there is no `mutants/`: no `.git`, no stale copy."""
    seen: list[bool] = []

    def mutate(_venv: str, _modules: list[str]) -> int:
        seen.append(Path("mutants").exists())
        return 0

    stand_in(monkeypatch, 0, "    pkg.add.x_add__mutmut_1: killed\n")
    monkeypatch.setattr(mutants_python, "mutate", mutate)
    root = support.package_tree(
        tmp_path / "repo", "add", support.ADD, support.SHARED_TESTS, track=track
    )
    (root / "mutants").mkdir()
    (root / "mutants" / "stale").write_text("")
    mutants_leg(root)
    status = launcher.ended(lambda: mutants_python.main([]))
    assert status == 0, capfd.readouterr().err
    assert seen == [False]


# What a change touches, judged in the gate (#2698, #3089): a change to a
# tree of a module of one function, one of two and one of a constant, on
# origin/main's tip.
GATED = "test:python-mutants: python"
CONSTS = '"""A constant."""\n\nLIMIT = 3\n'
DOUBLE = '''

def double(a: int) -> int:
    """Double."""
    return a * 2
'''
LISTED = (
    "    pkg.add.x_add__mutmut_1: {add}\n"
    "    pkg.sub.x_double__mutmut_1: {double}\n"
    "    pkg.sub.x_sub__mutmut_1: {sub}\n"
    "    pkg.sub.x_sub__mutmut_2: {sub}\n"
)
# What a row rewrites in a file, and what with.
Edit = tuple[str, str, str]
ADDED = ("pkg/add.py", '"""Add."""', '"""Add two."""')
SUBBED = ("pkg/sub.py", "one more", "one less")
DOUBLED = ("pkg/sub.py", '"""Double."""', '"""Twice."""')
LIMITED = ("pkg/consts.py", "3", "4")


@pytest.fixture
def gated(
    tmp_path: Path, mutants_gate: Callable[[Path], None], track: support.Track
) -> Callable[[list[Edit]], None]:
    """Plant the tree, commit it as the base, and step in.

    Returns:
        A function that makes each edit it is given.

    """
    root = support.package_tree(
        tmp_path / "repo", "add", support.ADD, support.SHARED_TESTS, track=track
    )
    (root / "pkg" / "sub.py").write_text(support.SUB + DOUBLE)
    (root / "pkg" / "consts.py").write_text(CONSTS)
    (root / "tools").mkdir()
    (root / "tools" / "x.py").write_text(support.ADD)
    track(root)
    mutants_gate(root)

    def touch(edits: list[Edit]) -> None:
        for name, old, new in edits:
            text = (root / name).read_text()
            assert old in text
            (root / name).write_text(text.replace(old, new))

    return touch


def judged_since(out: str) -> list[str]:
    """Read a gate run's log, past the line that names the base.

    Returns:
        The lines after it.

    """
    first, *rest = out.splitlines()
    assert first.startswith(f"{GATED}: judging what changed since ")
    return rest


def test_a_survivor_in_a_touched_function_is_red(
    gated: Callable[[list[Edit]], None],
    finished: Callable[[str, list[str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """By its module and function, its diff under it; mutmut given that function."""
    survivor = "pkg.add.x_add__mutmut_1"
    log = finished(
        LISTED.format(add="survived", sub="not checked", double="not checked"),
        [survivor],
    )
    gated([ADDED])
    status = mutants_python.main(["gate"])
    out, err = capfd.readouterr()
    assert status == 1
    assert err == (
        "test:python-mutants: pkg.add.add: 1 mutant(s) survived\n"
        f"  {survivor}\n" + DIFF.format(name=survivor)
    )
    assert judged_since(out) == [
        f"{GATED}: shard 1/1 judges 1 of 1 function(s):",
        "  pkg.add:add",
        f"{GATED}: 1 mutant(s), 0 killed, shard 1/1",
    ]
    assert log.read_text() == (
        f"run pkg.add.x_add__mutmut_*\nresults --all\nshow {survivor}\n"
    )


def test_a_survivor_in_the_other_function_of_the_file_is_not_judged(
    gated: Callable[[list[Edit]], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One of the file's two functions touched: its mutants alone are judged."""
    ran = stand_in(
        monkeypatch,
        0,
        LISTED.format(add="survived", sub="killed", double="survived"),
    )
    gated([SUBBED, LIMITED, ("tests/test_add.py", "== 5", "== 5.0")])
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert judged_since(out) == [
        f"{GATED}: shard 1/1 judges 1 of 1 function(s):",
        "  pkg.sub:sub",
        f"{GATED}: 2 mutant(s), 2 killed, shard 1/1",
    ]
    assert ran == [(VENV, ["pkg.sub:sub"])]


def test_touched_functions_that_hold_no_mutant_are_green_by_name(
    gated: Callable[[list[Edit]], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Mutmut exits 1 when no mutant matches its patterns (#2405)."""
    stand_in(monkeypatch, 1, "    pkg.add.x_add__mutmut_1: not checked\n")
    gated([DOUBLED])
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert judged_since(out) == [
        f"{GATED}: shard 1/1 judges 1 of 1 function(s):",
        "  pkg.sub:double",
        f"{GATED}: shard 1/1 holds none of the 1 mutant(s)",
    ]


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            (
                3,
                "    pkg.add.x_add__mutmut_1: not checked\n",
                "mutmut run exited 3; see above",
            ),
            id="a touched mutant listed",
        ),
        pytest.param((1, "", "mutmut run exited 1; see above"), id="nothing listed"),
        pytest.param((0, "", "mutmut generated no mutant"), id="a clean run"),
    ],
)
def test_a_gate_run_that_judged_nothing_it_should_is_red(
    row: tuple[int, str, str],
    gated: Callable[[list[Edit]], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Only a list of other functions' mutants alone excuses the exit."""
    status, text, why = row
    stand_in(monkeypatch, status, text)
    gated([ADDED])
    assert launcher.ended(lambda: mutants_python.main(["gate"])) == 1
    assert capfd.readouterr().err == f"{GATED}: {why}\n"


@pytest.mark.parametrize(
    "change",
    [
        pytest.param([("tools/x.py", "Add.", "Add two.")], id="outside"),
        pytest.param([LIMITED], id="a constant"),
        pytest.param([], id="deleted"),
    ],
)
def test_a_change_that_touches_no_function_starts_no_mutmut(
    change: list[Edit],
    gated: Callable[[list[Edit]], None],
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A file outside `source_paths`, a constant, a source file that is gone."""
    ran = stand_in(monkeypatch, 0, "    pkg.add.x_add__mutmut_1: survived\n")
    gated(change)
    if not change:
        Path("pkg/sub.py").unlink()
        track(Path.cwd())
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert judged_since(out) == [f"{GATED}: shard 1/1 holds none of the 0 function(s)"]
    assert ran == []


@pytest.mark.parametrize(
    ("shard", "mine"),
    [("1/2", ["pkg.add:add", "pkg.sub:sub"]), ("2/2", ["pkg.sub:double"])],
    ids=["first", "last"],
)
def test_two_shards_share_the_functions_of_one_module(
    shard: str,
    mine: list[str],
    gated: Callable[[list[Edit]], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sorted by module and name, each function in one shard."""
    ran = stand_in(
        monkeypatch, 0, LISTED.format(add="killed", sub="killed", double="killed")
    )
    gated([SUBBED, DOUBLED, ADDED])
    monkeypatch.setenv("MUTANTS_SHARD", shard)
    assert launcher.ended(lambda: mutants_python.main(["gate"])) == 0
    assert ran == [(VENV, mine)]


def test_a_shard_past_the_last_touched_function_starts_no_mutmut(
    gated: Callable[[list[Edit]], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One function touched, and the second of two shards: green, by name."""
    ran = stand_in(monkeypatch, 0, "    pkg.add.x_add__mutmut_1: survived\n")
    gated([ADDED])
    monkeypatch.setenv("MUTANTS_SHARD", "2/2")
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert judged_since(out) == [f"{GATED}: shard 2/2 holds none of the 1 function(s)"]
    assert ran == []


def test_the_gate_skips_a_tree_that_adopts_nothing(
    gated: Callable[[list[Edit]], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """No section: skipped by name, and no base asked for."""
    gated([ADDED])
    Path("setup.cfg").write_text("")
    assert launcher.ended(lambda: mutants_python.main(["gate"])) == 0
    assert capfd.readouterr() == (f"{GATED}: {NO_SECTION.why}, skipped\n", "")


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(([ADDED], 1), id="a function"),
        pytest.param(([ADDED, SUBBED, DOUBLED], 3), id="three functions"),
        pytest.param(([LIMITED], 0), id="a constant"),
        pytest.param(([("tests/test_add.py", "== 5", "== 5.0")], 0), id="a test"),
        pytest.param(([("setup.cfg", "tests/", "tests")], 0), id="the adoption"),
    ],
)
def test_the_runners_a_change_needs(
    row: tuple[list[Edit], int], gated: Callable[[list[Edit]], None]
) -> None:
    """One for each function touched, and none for no function (#3059, #3089)."""
    edits, want = row
    gated(edits)
    assert mutants_python.runners("refs/remotes/origin/main", 4) == want


def test_five_touched_functions_take_the_count_of_four(
    gated: Callable[[list[Edit]], None],
) -> None:
    """Never more runners than the repository's count."""
    gated([ADDED, SUBBED, DOUBLED])
    more = "".join(DOUBLE.replace("def double", f"def {name}") for name in "ab")
    Path("pkg/consts.py").write_text(CONSTS + more)
    assert mutants_python.runners("refs/remotes/origin/main", 4) == 4


def test_a_tree_without_python_mutation_needs_no_runner(
    gated: Callable[[list[Edit]], None],
) -> None:
    """Not adopted: none, whatever the change touches."""
    gated([ADDED])
    Path("setup.cfg").write_text("")
    assert mutants_python.runners("refs/remotes/origin/main", 3) == 0


@pytest.mark.parametrize("mode", ["", "weekly"])
def test_a_mode_the_leg_does_not_have_is_a_usage_error(
    mode: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Argparse's own refusal, before the tree is read."""
    with pytest.raises(SystemExit) as raised:
        mutants_python.main([mode])
    assert raised.value.code == support.USAGE
    said = f"argument mode: invalid choice: {mode!r} (choose from 'gate')"
    assert said in capfd.readouterr().err
