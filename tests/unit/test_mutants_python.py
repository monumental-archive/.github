"""The Python mutation leg, called in process with mutmut stood in (#2177, #2698).

The leg's own decisions, each row asserting its exact words: a pragma
with no reason or a region form red before anything runs, every
refusal said at once with the missing pytest after them, a malformed
shard, a configuration that does not parse or names nothing to
mutate, the first step's files or its skip, a shard that holds no
module or no mutant, a run that failed, a run whose list names no
mutant, and the findings, survivors' diffs, other mutants' endings
(#3198) and counts of a red shard.
What the gate judges of a change: this shard's share of the mutants of
the touched functions (#3089, #3829), which it lists first, the runners
the listing starts, and what the plan is told.
How the leg starts mutmut: `python -m mutmut` in the pytest environment, with no `-c` of
its own and nothing on its path, and `PYTEST_ADDOPTS` ending with the
belt's `-c` after a caller's value, in a session under a memory cap, which
says which killed mutants are its own (#3211); its
statuses written on as lines (#3177); the `mutants/` it starts from left
as it is, the second run of what a kept map does not kill, and how
`build` fills one (#3310). Which pragmas are asked about
together, in what copy, and which are refused. The verdict and the readers
of mutmut's names.
The rows that run the real mutmut are tests/repo/test_mutants_python.py's.
"""

import json
import os
import shlex
import signal
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import (
    decoded,
    findings,
    launcher,
    mutants_python,
    pytest_env,
    pytest_run,
    shard,
)
from belt.python_source import Comment
from belt.skipped import Skip
from belt.tree import MISE
from tests.support import sessions
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import standins

NO_SECTION = Skip("no mutmut configuration tracked (setup.cfg [mutmut])")
# The pytest environment's interpreter, which every mutmut run is given.
VENV = str(MISE / "pytest" / ".venv" / "bin" / "python")


# How the leg names itself in its log, run as the weekly task.
LABEL = "audit:mutants: python"


def stand_in(
    monkeypatch: pytest.MonkeyPatch, status: int, text: str
) -> list[tuple[str, list[str]]]:
    """Stand a finished mutmut in: its run's status and its list.

    Returns:
        Each run's interpreter and what it is named, as the leg makes them.

    """
    ran: list[tuple[str, list[str]]] = []

    def mutate(venv: str, tree: Path, named: list[str]) -> tuple[int, int]:
        assert tree == Path.cwd()
        ran.append((venv, named))
        return status, 0

    def listing(venv: str, tree: Path) -> str:
        assert (venv, tree) == (VENV, Path.cwd())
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


def test_a_file_that_is_not_utf8_is_refused_beside_the_others(
    tmp_path: Path, mutants_leg: support.Enter, track: support.Track
) -> None:
    """Its pragmas cannot be read, and the tracked copy is said too (#3834)."""
    (tmp_path / "mutants").mkdir()
    (tmp_path / "mutants" / "stale.txt").write_text("a copy\n")
    root = support.package_tree(
        tmp_path, "calc", support.CALC, support.CALC_TESTS, track=track
    )
    (root / "pkg" / "calc.py").write_bytes(b"# \xff\n")
    mutants_leg(root)
    with pytest.RaisesGroup(decoded.UndecodableError, findings.RefusedError) as raised:
        mutants_python.prepare()
    assert [str(refusal) for refusal in raised.value.exceptions] == [
        "not UTF-8: byte 2 cannot be decoded",
        "mutants/ is tracked; mutmut writes its copy there",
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


def test_a_module_s_shard_judges_none_of_another_module_s_mutants(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`pkg.x*` reaches `pkg.xtra`'s mutants too: only `pkg`'s own are judged."""
    stand_in(
        monkeypatch,
        0,
        "    pkg.x_one__mutmut_1: killed\n    pkg.xtra.x_one__mutmut_1: survived\n",
    )
    root = support.package_tree(
        tmp_path / "repo", "xtra", support.ADD, support.SHARED_TESTS, track=track
    )
    mutants_leg(root, "1/2")
    status = launcher.ended(lambda: mutants_python.main([]))
    assert (status, capfd.readouterr()) == (
        0,
        (f"{LABEL}: 1 mutant(s), 1 killed (0 by the memory cap), shard 1/2\n", ""),
    )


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
        "audit:mutants: setup.cfg: does not parse: While reading from"
        " '<string>' [line  2]: section 'mutmut' already exists\n"
    )


def test_a_value_configparser_cannot_interpolate_is_red_by_name(
    tmp_path: Path, mutants_leg: support.Enter, track: support.Track
) -> None:
    """A bare `%`, which mutmut's own reading of the section ends on too (#3661)."""
    setup = "[mutmut]\nsource_paths = 50%/\n"
    mutants_leg(
        support.package_tree(
            tmp_path, "calc", support.CALC, support.CALC_TESTS, setup=setup, track=track
        )
    )
    with pytest.raises(findings.RefusedError) as raised:
        mutants_python.configuration()
    assert raised.value.subject == "setup.cfg"
    assert str(raised.value) == (
        "does not parse: '%' must be followed by '%' or '(', found: '%/'"
    )


def test_a_source_path_no_path_can_hold_is_refused(
    tmp_path: Path, mutants_leg: support.Enter, track: support.Track
) -> None:
    """A NUL, which git could not be started with (#3685)."""
    setup = "[mutmut]\nsource_paths = a\0b\n"
    mutants_leg(
        support.package_tree(
            tmp_path, "calc", support.CALC, support.CALC_TESTS, setup=setup, track=track
        )
    )
    with pytest.raises(findings.RefusedError) as raised:
        mutants_python.adoption()
    assert str(raised.value) == (
        "a line of setup.cfg [mutmut] source_paths is not a path"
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
    assert ran == [(VENV, ["pkg.add.x*"])]
    assert out == f"{LABEL}: 1 mutant(s), 1 killed (0 by the memory cap), shard 2/2\n"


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
        (
            f"{LABEL}: 1 mutant(s), 1 killed (0 by the memory cap), shard 1/1\n",
            "",
        ),
    )
    assert ran == [(VENV, ["pkg.x*", "pkg.__main__.x*", "pkg.chain.x*"])]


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
# Each command is logged, a run's patterns aside. The tests that ran are
# the file of the mutant's name and `.tests`. A run leaves what mutmut
# keeps for pkg/chain.py, where a row gives it.
MUTMUT = """#!/bin/sh
here="${0%/*}"
printf '%s\\n' "$3 $4" >> "$here/log"
case "$3" in
run)
    if [ -f "$here/kept" ]; then
        mkdir -p mutants/pkg
        cp "$here/kept" mutants/pkg/chain.py.meta
    fi
    [ ! -f "$here/status" ] || exit "$(cat "$here/status")"
    ;;
results) cat "$here/results" ;;
show)
    if [ ! -f "$here/$4" ]; then
        echo "Could not find mutant $4" >&2
        exit 1
    fi
    cat "$here/$4"
    ;;
tests-for-mutant)
    if [ ! -f "$here/$4.tests" ]; then
        echo "Failed to load stats" >&2
        exit 1
    fi
    cat "$here/$4.tests"
    ;;
esac
"""
# Two tests, as mutmut 3.10.0's `tests-for-mutant` names them.
RAN = """tests/unit/test_chain.py::test_total
tests/unit/test_chain.py::test_twice
"""
RAN_LINES = """    tests ran: tests/unit/test_chain.py::test_total
    tests ran: tests/unit/test_chain.py::test_twice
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
def caps(monkeypatch: pytest.MonkeyPatch) -> sessions.Caps:
    """Start mutmut bare, on four CPUs, so a row starts no belt in a child.

    Returns:
        The cap of each session.

    """
    monkeypatch.setattr(os, "process_cpu_count", lambda: 4)
    return sessions.bare(monkeypatch)


def capped_at(caps: sessions.Caps) -> int:
    """Read the figure of the one session a row started.

    What it ended is written out of the tree, and goes with the run.

    Returns:
        Its bytes.

    """
    (cap,) = caps.asked
    assert cap is not None
    assert cap.capped.is_absolute()
    assert not cap.capped.parent.exists()
    return cap.data


class Finished(Protocol):
    """Plant a finished mutmut: its list, what it can show and what it kept."""

    def __call__(self, listing: str, shown: list[str], kept: str = "") -> Path:
        """Plant it; nothing is kept where nothing is given."""


def coded(codes: dict[str, int | None]) -> str:
    """Write what mutmut keeps of these mutants' codes.

    Returns:
        The `.meta` file's text, the keys the leg does not read left out.

    """
    return json.dumps({"exit_code_by_key": codes})


@pytest.fixture
def finished(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caps: sessions.Caps,
    store: standins.Store,
) -> Finished:
    """Plant a finished mutmut as the pytest environment's interpreter.

    Returns:
        A function that returns the log of the commands it was given.

    """
    assert caps.asked == []
    here = tmp_path / "finished"
    here.mkdir()

    def plant(listing: str, shown: list[str], kept: str = "") -> Path:
        (here / "results").write_text(listing)
        if kept:
            (here / "kept").write_text(kept)
        for name in shown:
            (here / name).write_text(DIFF.format(name=name))
            (here / f"{name}.tests").write_text(RAN)
        python = store.plant(here / "mutmut", MUTMUT)

        def interpreter(*, subject: str) -> str:
            assert subject == "python"
            return str(python)

        monkeypatch.setattr(pytest_env, "python", interpreter)
        return here / "log"

    return plant


@pytest.fixture
def in_chain(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    finished: Finished,
) -> Finished:
    """Step into the shard that judges pkg/chain.py, mutmut still to plant.

    Returns:
        What plants it.

    """
    mutants_leg(
        support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track), "3/3"
    )
    return finished


def test_a_red_shard_names_its_mutants_and_writes_its_counts(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    finished: Finished,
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
        coded({f"pkg.chain.x_untested__mutmut_{n}": 33 for n in (1, 2)}),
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
        + RAN_LINES
        + "audit:mutants: 2 mutant(s) no tests: no test reaches them in process\n"
        "  pkg.chain.x_untested__mutmut_1: exit 33\n"
        "  pkg.chain.x_untested__mutmut_2: exit 33\n"
    )
    assert out == f"{LABEL}: 5 mutant(s), 2 killed (0 by the memory cap), shard 3/3\n"
    tsv = (tmp_path / "summary" / "python.tsv").read_text()
    assert tsv == "3/3\t5\t2\t3\t0\tshard\n"
    assert log.read_text() == (
        f"run pkg.chain.x*\nresults --all\nshow {survivor}\n"
        f"tests-for-mutant {survivor}\n"
    )


def test_a_shard_with_no_survivor_starts_no_show(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    finished: Finished,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Red by a mutant no test reaches: its name, and mutmut asked for no diff."""
    untested = "pkg.chain.x_untested__mutmut_1"
    log = finished(f"    {untested}: no tests\n", [], coded({untested: 33}))
    mutants_leg(
        support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track), "3/3"
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    assert status == 1
    assert capfd.readouterr().err == (
        "audit:mutants: 1 mutant(s) no tests: no test reaches them in process\n"
        f"  {untested}: exit 33\n"
    )
    assert log.read_text() == "run pkg.chain.x*\nresults --all\n"


def test_what_mutmut_cannot_tell_is_refused_and_hides_no_finding(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    finished: Finished,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The first survivor's diff and tests are refused by name; not the second's."""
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
        " exited 1; see above\n"
        "audit:mutants: python: mutmut tests-for-mutant"
        " pkg.chain.x_total__mutmut_1 exited 1:\n"
        "  Failed to load stats\n"
        + DIFF.format(name="pkg.chain.x_total__mutmut_2")
        + RAN_LINES
    )
    assert out == f"{LABEL}: 2 mutant(s), 0 killed (0 by the memory cap), shard 3/3\n"


def test_a_mutant_mutmut_did_not_judge_is_named_with_what_ended_it(
    in_chain: Finished, capfd: pytest.CaptureFixture[str]
) -> None:
    """The code mutmut kept, a line each, under the messages as they were (#3198)."""
    name = "pkg.chain.x_total__mutmut_"
    in_chain(
        f"    {name}1: suspicious\n    {name}2: segfault\n    {name}3: not checked\n",
        [],
        coded({f"{name}1": 35, f"{name}2": -11, f"{name}3": None}),
    )
    assert mutants_python.main([]) == 1
    why = "an outcome that is not a kill"
    assert capfd.readouterr().err == (
        f"audit:mutants: 1 mutant(s) not checked: {why}\n"
        f"  {name}3: no ending kept\n"
        f"audit:mutants: 1 mutant(s) segfault: {why}\n"
        f"  {name}2: signal SIGSEGV\n"
        f"audit:mutants: 1 mutant(s) suspicious: {why}\n"
        f"  {name}1: exit 35\n"
    )


def test_a_mutant_the_memory_cap_killed_is_killed(
    tmp_path: Path,
    in_chain: Finished,
    caps: sessions.Caps,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """In a run the cap ended part of, a `segfault` whose code is a kill's (#3211).

    One another signal ended stays red, and so does one with no code.
    """
    caps.ended = "python\n"
    name = "pkg.chain.x_total__mutmut_"
    statuses = ("segfault", "segfault", "segfault", "segfault", "killed")
    in_chain(
        "".join(f"    {name}{n}: {said}\n" for n, said in enumerate(statuses, 1)),
        [],
        coded({f"{name}1": -9, f"{name}2": -11, f"{name}3": None, f"{name}4": -9}),
    )
    assert mutants_python.main([]) == 1
    out, err = capfd.readouterr()
    assert err == (
        "audit:mutants: 2 mutant(s) segfault: an outcome that is not a kill\n"
        f"  {name}2: signal SIGSEGV\n  {name}3: no ending kept\n"
    )
    assert out == (f"{LABEL}: 5 mutant(s), 3 killed (2 by the memory cap), shard 3/3\n")
    tsv = (tmp_path / "summary" / "python.tsv").read_text()
    assert tsv == "3/3\t5\t3\t2\t0\tshard\n"


def test_a_killed_mutant_is_red_where_the_memory_cap_ended_nothing(
    in_chain: Finished, capfd: pytest.CaptureFixture[str]
) -> None:
    """Something else sent the signal, and the suite noticed nothing."""
    name = "pkg.chain.x_total__mutmut_1"
    in_chain(f"    {name}: segfault\n", [], coded({name: -9}))
    assert mutants_python.main([]) == 1
    assert capfd.readouterr().err == (
        "audit:mutants: 1 mutant(s) segfault: an outcome that is not a kill\n"
        f"  {name}: signal SIGKILL\n"
    )


@pytest.mark.parametrize(
    ("kept", "why"),
    [
        (
            "",
            "[Errno 2] No such file or directory: 'mutants/pkg/chain.py.meta'",
        ),
        ("[]", "the state is not an object"),
    ],
    ids=["no file", "another type"],
)
def test_a_code_that_does_not_read_is_refused_once_where_the_cap_ended_a_run(
    in_chain: Finished,
    caps: sessions.Caps,
    capfd: pytest.CaptureFixture[str],
    kept: str,
    why: str,
) -> None:
    """With its mutant, and the run is still judged."""
    caps.ended = "python\n"
    name = "pkg.chain.x_total__mutmut_1"
    in_chain(f"    {name}: segfault\n", [], kept)
    assert mutants_python.main([]) == 1
    assert capfd.readouterr().err == (
        f"audit:mutants: mutants/pkg/chain.py.meta: the ending of {name} does not"
        f" read: {why}\n"
        "audit:mutants: 1 mutant(s) segfault: an outcome that is not a kill\n"
        f"  {name}\n"
    )


def test_a_run_the_memory_cap_ended_says_so(
    tmp_path: Path,
    in_chain: Finished,
    caps: sessions.Caps,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Mutmut itself, or its baseline: nothing judged, and why (#3211)."""
    caps.ended = "python\n"
    in_chain("    pkg.chain.x_total__mutmut_1: not checked\n", [])
    (tmp_path / "finished" / "status").write_text("137")
    assert launcher.ended(lambda: mutants_python.main([])) == 1
    assert capfd.readouterr().err == (
        "audit:mutants: python: mutmut run exited 137; the memory cap ended a"
        " process of it; see above\n"
    )


@pytest.mark.parametrize(
    ("code", "said"),
    [
        (0, "exit 0"),
        (4, "exit 4"),
        (-1, "signal SIGHUP"),
        (-15, "signal SIGTERM"),
        (-200, "signal 200"),
    ],
)
def test_an_ending_is_an_exit_or_a_signal_by_its_name(code: int, said: str) -> None:
    """A signal the system has no name for is its number."""
    assert mutants_python.ending("m", {"m": code}) == said


@pytest.mark.parametrize(
    ("kept", "why"),
    [
        pytest.param(
            "",
            "[Errno 2] No such file or directory: 'mutants/pkg/chain.py.meta'",
            id="no file",
        ),
        pytest.param("[]", "the state is not an object", id="another type"),
        pytest.param("{}", "exit_code_by_key is not an object", id="no codes"),
        pytest.param(
            '{"exit_code_by_key": {"pkg.chain.x_total__mutmut_2": 35}}',
            "exit_code_by_key does not name it",
            id="another mutant's",
        ),
        pytest.param(
            '{"exit_code_by_key": {"pkg.chain.x_total__mutmut_1": "35"}}',
            "its code is not an integer",
            id="a code of another type",
        ),
    ],
)
def test_an_ending_that_does_not_read_is_refused_and_hides_no_finding(
    kept: str,
    why: str,
    in_chain: Finished,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """By the mutant's name; the mutant is still named under its outcome."""
    name = "pkg.chain.x_total__mutmut_1"
    in_chain(f"    {name}: suspicious\n", [], kept)
    assert mutants_python.main([]) == 1
    assert capfd.readouterr().err == (
        "audit:mutants: mutants/pkg/chain.py.meta:"
        f" the ending of {name} does not read: {why}\n"
        "audit:mutants: 1 mutant(s) suspicious: an outcome that is not a kill\n"
        f"  {name}\n"
    )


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


def test_pytest_addopts_no_shell_could_split_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The caller's value is named, before mutmut starts (#3661)."""
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k 'one")
    with pytest.raises(findings.RefusedError) as raised:
        mutants_python.environment()
    assert raised.value.subject == "python"
    assert str(raised.value) == "PYTEST_ADDOPTS does not parse: No closing quotation"


@pytest.fixture
def interpreter(tmp_path: Path, store: standins.Store) -> str:
    """Plant an interpreter that says how it was started, and exits 3.

    Returns:
        Its path.

    """
    body = '#!/bin/sh\nprintf \'%s\\n\' "$*" "$PYTEST_ADDOPTS"\nexit 3\n'
    return str(store.plant(tmp_path / "python", body))


def test_a_run_starts_mutmut_as_a_module_and_prints_to_the_log(
    interpreter: str, caps: sessions.Caps, capfd: pytest.CaptureFixture[str]
) -> None:
    """`-m mutmut run` and what it is named, under the belt's configuration.

    Its session is capped at 2 GiB for each of four CPUs (#3211).
    """
    done = mutants_python.mutate(interpreter, Path.cwd(), ["pkg.x*", "pkg.add.x*"])
    assert done == (3, 0)
    options = shlex.join(["-c", str(pytest_run.CONFIG)])
    assert capfd.readouterr() == (f"-m mutmut run pkg.x* pkg.add.x*\n{options}\n", "")
    assert capped_at(caps) == 8 << 30


LEADER = """#!/bin/sh
printf 'group %s of %s\n' "$(ps -o pgid= -p $$ | tr -d ' ')" "$$"
pwd -P
"""


@pytest.mark.usefixtures("caps")
def test_mutmut_leads_a_session_of_its_own_in_the_tree(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], store: standins.Store
) -> None:
    """What the leg ends is mutmut and all it started, never the leg's own."""
    python = store.plant(tmp_path / "python", LEADER)
    assert mutants_python.mutate(str(python), tmp_path, ["pkg"]) == (0, 0)
    said, where = capfd.readouterr().out.splitlines()
    _, group, _, process = said.split()
    assert group == process
    assert where == str(tmp_path.resolve())


STOPPED = """#!/bin/sh
printf '\\r1/9\\r2/9'
kill -TERM "$PPID"
exec sleep 600
"""


@pytest.mark.usefixtures("caps")
def test_a_stopped_leg_writes_the_status_mutmut_had_come_to(
    tmp_path: Path,
    outer_stops: Callable[[int, object], None],
    flushed: Callable[[], support.Flushed],
    store: standins.Store,
) -> None:
    """Cancelled, it says how far it was, and exits as the signal does."""
    python = store.plant(tmp_path / "python", STOPPED)
    out = flushed()
    with pytest.raises(SystemExit) as ended:
        mutants_python.mutate(str(python), tmp_path, ["pkg"])
    assert ended.value.code == 128 + signal.SIGTERM
    assert out.getvalue().splitlines()[-1] == "2/9"
    assert signal.getsignal(signal.SIGTERM) == outer_stops


class Clock:
    """The seconds a row sets."""

    def __init__(self) -> None:
        """Start at an hour, which is no special time."""
        self.now = 3600.0

    def __call__(self) -> float:
        """Read it.

        Returns:
            The seconds.

        """
        return self.now


# What mutmut 3.10.0 writes: each status after a return, padded over the
# last, the final one of a phase ended by a newline. By the second.
RECORDED = (
    (0, "\r⠋ Generating mutants\n    done in 3122ms (3 files mutated)\n"),
    (1, "\r⠙ Running stats     "),
    (2, "\r⠹ Running stats"),
    (3, "\n    done\nRunning mutation testing\n"),
    (4, "\r⠸ 1/900  🎉 1 🫥 0"),
    (5, "\r⠼ 2/900  🎉 2 🫥 0"),
    (6, "\r⠴ 3/900  🎉 3 🫥 0"),
    (60, ""),
    (61, ""),
    (62, "\r⠦ 9/900  🎉 9 🫥 0\r⠧ 10/900  🎉 10 🫥 0"),
    (120, "\r⠇ 80/900  🎉 80 🫥 0"),
    (121, "\r⠏ 81/900  🎉 81 🫥 0"),
    (122, "\r⠋ 900/900  🎉 900 🫥 0"),
)


def test_mutmuts_statuses_are_one_line_a_minute_and_a_last_one(
    flushed: Callable[[], support.Flushed],
) -> None:
    """Every line of its own passes as it is, and each is flushed as written."""
    out = flushed()
    clock = Clock()
    progress = mutants_python.Progress(clock)
    for second, text in RECORDED:
        clock.now = 3600.0 + second
        progress.read(text.encode())
    progress.end()
    lines = [
        "⠋ Generating mutants",
        "    done in 3122ms (3 files mutated)",
        "⠙ Running stats",
        "⠹ Running stats",
        "    done",
        "Running mutation testing",
        "⠦ 9/900  🎉 9 🫥 0",
        "⠏ 81/900  🎉 81 🫥 0",
        "⠋ 900/900  🎉 900 🫥 0",
    ]
    assert out.getvalue().splitlines() == lines
    assert len(out.at) == len(lines)


@pytest.mark.parametrize(
    ("reads", "said"),
    [
        pytest.param([b"one\n", b"\n", b"two  \n"], "one\n\ntwo  \n", id="lines"),
        pytest.param([b"\r1/9\r", b"", b""], "1/9\n", id="a status once"),
        pytest.param([b"\r\r \r"], "", id="nothing on the line"),
        pytest.param([b"\r1/9\r\n"], "1/9\n", id="both ends together"),
        pytest.param([b"\r1/9\r9/9\nend\n"], "9/9\nend\n", id="written over"),
        pytest.param([b"\xf0\x9f", b"\x8e\x89\n"], "🎉\n", id="half a character"),
        pytest.param([b"\xff\n"], "\ufffd\n", id="no character"),
        pytest.param([b"cut o", b"ff"], "cut off\n", id="no end"),
    ],
)
def test_what_mutmut_writes_reads_as_a_terminal_shows_it(
    reads: list[bytes], said: str, flushed: Callable[[], support.Flushed]
) -> None:
    """However its output is cut into reads, within the first minute."""
    out = flushed()
    progress = mutants_python.Progress(Clock())
    for read in reads:
        progress.read(read)
    progress.end()
    assert out.getvalue() == said


def test_the_list_is_every_mutants_read_whatever_the_exit(
    interpreter: str,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`-m mutmut results --all true`, returned and never printed."""
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    said = mutants_python.listing(interpreter, Path.cwd())
    assert said == "-m mutmut results --all true\n\n"
    assert capfd.readouterr() == ("", "")


def test_a_list_that_is_not_text_is_refused(
    tmp_path: Path, store: standins.Store
) -> None:
    """It decides what is judged, so no byte of it is guessed at (#3661)."""
    python = store.plant(tmp_path / "python", "#!/bin/sh\nprintf 'a\\377'\n")
    with pytest.raises(findings.RefusedError) as raised:
        mutants_python.listing(str(python), tmp_path)
    assert raised.value.subject == "python"
    assert str(raised.value) == (
        "mutmut's list does not read: not UTF-8: byte 1 cannot be decoded"
    )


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


@pytest.mark.parametrize(
    ("said", "lines"),
    [
        pytest.param(RAN, RAN_LINES, id="two"),
        pytest.param("", "    tests ran: none recorded\n", id="none"),
    ],
)
def test_the_tests_that_ran_are_named_one_a_line(
    said: str,
    lines: str,
    finished: Finished,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """What `tests-for-mutant` prints, or that it recorded none (#3177)."""
    name = "pkg.chain.x_total__mutmut_1"
    here = finished("", [name]).parent
    (here / f"{name}.tests").write_text(said)
    mutants_python.tests_ran(str(here / "mutmut"), name)
    assert capfd.readouterr() == ("", lines)


def test_a_test_whose_name_is_not_text_is_named_with_the_byte_escaped(
    tmp_path: Path, store: standins.Store, capfd: pytest.CaptureFixture[str]
) -> None:
    """The finding it stands under is still written whole (#3661)."""
    python = store.plant(tmp_path / "python", "#!/bin/sh\nprintf 't\\377\\n'\n")
    mutants_python.tests_ran(str(python), "m")
    assert capfd.readouterr() == ("", "    tests ran: t\\xff\n")


def test_tests_mutmut_cannot_name_are_refused_whole(
    finished: Finished,
) -> None:
    """Its exit, its words, and the leg as the subject."""
    here = finished("", []).parent
    with pytest.raises(findings.RefusedError) as raised:
        mutants_python.tests_ran(str(here / "mutmut"), "gone")
    refused = raised.value
    assert str(refused) == "mutmut tests-for-mutant gone exited 1:"
    assert (refused.subject, refused.detail) == ("python", ("Failed to load stats",))


# Pragmas of a method, of a function that holds two, and of no function.
HELD = """X = 1  # pragma: no mutate -- a constant


class Box:
    def size(self) -> int:
        return 2  # pragma: no mutate -- a size


def total(a: int, b: int) -> int:
    first = a  # pragma: no mutate -- the first
    return first + b  # pragma: no mutate -- the sum
"""
SITES = (
    (1, "# pragma: no mutate -- a constant", ""),
    (6, "# pragma: no mutate -- a size", "Box.size"),
    (10, "# pragma: no mutate -- the first", "total"),
    (11, "# pragma: no mutate -- the sum", "total"),
)
# The module's four pragmas, in its order.
type Four = tuple[
    mutants_python.Pragma,
    mutants_python.Pragma,
    mutants_python.Pragma,
    mutants_python.Pragma,
]


@pytest.fixture
def four() -> Four:
    """Read the sites as the leg holds them.

    Returns:
        The constant's, the method's and the function's two.

    """
    constant, size, first, total = (
        mutants_python.Pragma(
            "pkg/m.py", Comment(line, HELD.index(words), words), function
        )
        for line, words, function in SITES
    )
    return constant, size, first, total


@pytest.fixture
def holding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Plant the module of pragmas, and step in.

    Returns:
        Its path.

    """
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "m.py").write_text(HELD)
    monkeypatch.chdir(tmp_path)
    return "pkg/m.py"


def test_each_pragma_is_found_with_the_function_that_holds_it(
    holding: str, four: Four
) -> None:
    """Named as mutmut names a function, and none for a module's constant."""
    assert mutants_python.held(holding) == [*four]


def test_a_pragma_in_a_nested_class_s_method_is_held_by_it(holding: str) -> None:
    """Under the name its mutants have, so the leg finds what it hides (#3310)."""
    Path(holding).write_text(
        "class Outer:\n    class Inner:\n        def size(self) -> int:\n"
        "            return 2  # pragma: no mutate -- a size\n"
    )
    (pragma,) = mutants_python.held(holding)
    mutant = "pkg.m.xǁOuterǁInnerǁsize__mutmut_1"
    assert pragma.key() == mutants_python.function_of(mutant)
    assert pragma.function == "Outer.Inner.size"


def test_a_round_asks_about_one_pragma_of_every_function(four: Four) -> None:
    """As many rounds as the most one function holds, and none for none."""
    constant, size, first, total = four
    assert mutants_python.rounds([*four]) == [[constant, size, first], [total]]
    assert mutants_python.rounds([]) == []


# An interpreter whose run keeps the copy it was started in and prints the
# file `said` beside it, and whose list is the file `results` there.
GENERATES = """#!/bin/sh
here="${0%/*}"
case "$3" in
run) cp -R . "$here/copy"; echo "$PYTEST_ADDOPTS|$4"; cat "$here/said"; exit 1 ;;
results) test -d tests && cat "$here/results" ;;
esac
"""


def generator(store: standins.Store, folder: Path, said: str, listed: str) -> str:
    """Plant that interpreter.

    Returns:
        Its path.

    """
    here = folder / "generator"
    python = store.plant(here / "python", GENERATES)
    (here / "said").write_text(f"{said}\n")
    (here / "results").write_text(listed)
    return str(python)


def test_a_generation_is_of_the_files_alone(
    tmp_path: Path,
    caps: sessions.Caps,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each file at its path with the text given, and no test beside them.

    The list is the copy's: where the leg stands holds no `tests/`, and the
    stand-in lists nothing there.
    """
    monkeypatch.chdir(tmp_path)
    names = ["pkg.m.x_total__mutmut_1", "pkg.m.xǁBoxǁsize__mutmut_1"]
    listed = "".join(f"    {name}: not checked\n" for name in names)
    venv = generator(store, tmp_path, mutants_python.GENERATED, listed)
    sources = {"pkg/deep/n.py": "Y = 2\n", "pkg/m.py": HELD, "pkg/a.py": "Z = 3\n"}
    assert mutants_python.generated(venv, sources) == names
    copy = tmp_path / "generator" / "copy"
    assert {path: (copy / path).read_text() for path in sources} == sources
    assert (copy / "setup.cfg").read_text() == (
        "[mutmut]\nsource_paths =\n    pkg/deep/n.py\n    pkg/m.py\n    pkg/a.py\n"
        "pytest_add_cli_args_test_selection = tests/\n"
    )
    assert sorted(p.name for p in copy.iterdir()) == ["pkg", "setup.cfg", "tests"]
    assert list((copy / "tests").iterdir()) == []
    assert capped_at(caps) == 8 << 30


def test_files_are_bared_of_the_pragmas_asked_about_alone(
    holding: str, four: Four
) -> None:
    """Two pragmas gone from one file and one from another; the rest stand."""
    other = Path("pkg/n.py")
    other.write_text("Y = 2  # pragma: no mutate -- a constant\n")
    _, size, first, _ = four
    beside = mutants_python.Pragma(
        str(other), Comment(1, 7, "# pragma: no mutate -- a constant"), ""
    )
    assert mutants_python.bared([beside, size, first]) == {
        str(other): "Y = 2  \n",
        holding: HELD.replace(size.comment.words, "").replace(first.comment.words, ""),
    }


@pytest.mark.usefixtures("caps")
def test_a_generation_mutmut_did_not_finish_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
) -> None:
    """Its list would hold no mutant to judge: its exit and its words."""
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    venv = generator(store, tmp_path, "BrokenProcessPool", "")
    with pytest.raises(findings.RefusedError) as raised:
        mutants_python.generated(venv, {"pkg/m.py": HELD})
    refused = raised.value
    assert str(refused) == ("mutmut run exited 1 before it had generated the mutants:")
    options = shlex.join(["-c", str(pytest_run.CONFIG)])
    assert refused.detail == (f"{options}|no.mutant", "BrokenProcessPool")
    assert refused.subject == "python"


def test_a_generation_the_memory_cap_ended_says_so(
    tmp_path: Path, caps: sessions.Caps, store: standins.Store
) -> None:
    """Beside its exit, as for the run itself (#3211)."""
    caps.ended = "python\n"
    venv = generator(store, tmp_path, "BrokenProcessPool", "")
    with pytest.raises(
        findings.RefusedError,
        match=r" the mutants; the memory cap ended a process of it:$",
    ):
        mutants_python.generated(venv, {"pkg/m.py": HELD})


@pytest.fixture
def asked(
    four: Four,
    monkeypatch: pytest.MonkeyPatch,
) -> list[list[mutants_python.Pragma]]:
    """Stand the generations in: two of the four hide a mutant, `size` and `total`.

    Returns:
        Each generation's pragmas, as the leg asks.

    """
    _, size, _, total = four
    hidden = {size: "pkg.m.xǁBoxǁsize__mutmut_1", total: "pkg.m.x_total__mutmut_4"}
    made: list[list[mutants_python.Pragma]] = []

    def bared(dropped: list[mutants_python.Pragma]) -> dict[str, str]:
        made.append(dropped)
        return {pragma.comment.words: "" for pragma in dropped}

    def generated(venv: str, sources: dict[str, str]) -> list[str]:
        assert venv == VENV
        gained = [
            name for pragma, name in hidden.items() if pragma.comment.words in sources
        ]
        return [f"pkg.m.x_total__mutmut_{n}" for n in (1, 2, 3)] + gained

    monkeypatch.setattr(mutants_python, "bared", bared)
    monkeypatch.setattr(mutants_python, "generated", generated)
    return made


WRITTEN = "".join(f"    pkg.m.x_total__mutmut_{n}: killed\n" for n in (1, 2, 3))


@pytest.mark.usefixtures("holding")
def test_a_pragma_whose_function_gains_no_mutant_without_it_is_red(
    four: Four,
    asked: list[list[mutants_python.Pragma]],
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each by its site: the constant's, and one of the function's two."""
    as_task("audit:mutants")
    stand_in(monkeypatch, 0, WRITTEN)
    assert mutants_python.stale(VENV, ["pkg/m.py"])
    constant, size, first, total = four
    assert asked == [[constant, size, first], [total]]
    assert capfd.readouterr() == (
        "",
        (
            "audit:mutants: pkg/m.py:1: removing this pragma alone adds no mutant\n"
            "audit:mutants: pkg/m.py:10: removing this pragma alone adds no mutant\n"
        ),
    )


def test_pragmas_that_each_hide_a_mutant_are_green(
    holding: str,
    four: Four,
    asked: list[list[mutants_python.Pragma]],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every one asked about, and nothing said."""
    stand_in(monkeypatch, 0, WRITTEN)
    _, size, _, total = four
    monkeypatch.setattr(mutants_python, "held", lambda _path: [size, total])
    assert not mutants_python.stale(VENV, [holding])
    assert asked == [[size, total]]
    assert capfd.readouterr() == ("", "")


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(("1/3", "pkg/__init__.py", 0), id="another shard's"),
        pytest.param(("3/3", "pkg/chain.py", 1), id="this shard's"),
    ],
)
def test_a_stale_pragma_is_red_in_the_shard_that_mutates_its_file(
    row: tuple[str, str, int],
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """3/3 holds pkg.chain; every mutant of either shard was killed."""
    shard, file, status = row
    asked: list[list[str]] = []

    def stale(venv: str, files: list[str]) -> bool:
        assert venv == VENV
        asked.append(files)
        return files == ["pkg/chain.py"]

    stand_in(monkeypatch, 0, "    pkg.chain.x_total__mutmut_1: killed\n")
    monkeypatch.setattr(mutants_python, "stale", stale)
    mutants_leg(
        support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track), shard
    )
    assert launcher.ended(lambda: mutants_python.main([])) == status
    assert asked == [[file]]


def test_the_gate_asks_about_no_pragma(
    gated: Callable[[list[Edit]], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The weekly run judges them: a pull request pays for no generation of one."""

    def stale(_venv: str, _files: list[str]) -> bool:
        raise AssertionError

    stand_in(monkeypatch, 0, "    pkg.add.x_add__mutmut_1: killed\n")
    generates(monkeypatch, ["pkg.add.x_add__mutmut_1"])
    monkeypatch.setattr(mutants_python, "stale", stale)
    gated([ADDED])
    assert mutants_python.main(["gate"]) == 0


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
# The names in LISTED: every mutant of the tree.
EVERY = [line.split(":")[0].strip() for line in LISTED.splitlines()]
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


def generates(monkeypatch: pytest.MonkeyPatch, names: list[str]) -> list[list[str]]:
    """Stand the generation in: the mutants it names, whatever files it is given.

    Returns:
        Each generation's files, each checked to hold the tree's own text.

    """
    asked: list[list[str]] = []

    def generated(venv: str, sources: dict[str, str]) -> list[str]:
        assert venv == VENV
        assert sources == {path: Path(path).read_text() for path in sources}
        asked.append([*sources])
        return names

    monkeypatch.setattr(mutants_python, "generated", generated)
    return asked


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
    finished: Finished,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """By its module and function, its diff under it; mutmut given its name."""
    survivor = "pkg.add.x_add__mutmut_1"
    log = finished(
        LISTED.format(add="survived", sub="not checked", double="not checked"),
        [survivor],
    )
    python = str(log.parent / "mutmut")
    monkeypatch.setattr(
        mutants_python,
        "generated",
        lambda venv, sources: (
            EVERY if (venv, [*sources]) == (python, ["pkg/add.py"]) else []
        ),
    )
    gated([ADDED])
    status = mutants_python.main(["gate"])
    out, err = capfd.readouterr()
    assert status == 1
    assert err == (
        "test:python-mutants: pkg.add.add: 1 mutant(s) survived\n"
        f"  {survivor}\n" + DIFF.format(name=survivor) + RAN_LINES
    )
    assert judged_since(out) == [
        f"{GATED}: shard 1/1 judges 1 of 1 mutant(s):",
        "  pkg.add:add: 1",
        f"{GATED}: 1 mutant(s), 0 killed (0 by the memory cap), shard 1/1",
    ]
    assert log.read_text() == (
        f"run {survivor}\nresults --all\nshow {survivor}\ntests-for-mutant {survivor}\n"
    )


def test_a_survivor_in_the_other_function_of_the_file_is_not_judged(
    gated: Callable[[list[Edit]], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One of the file's two functions touched: its mutants alone are judged.

    The file that holds it is the one mutmut generates.
    """
    ran = stand_in(
        monkeypatch,
        0,
        LISTED.format(add="survived", sub="killed", double="survived"),
    )
    asked = generates(monkeypatch, EVERY)
    gated([SUBBED, LIMITED, ("tests/test_add.py", "== 5", "== 5.0")])
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert judged_since(out) == [
        f"{GATED}: shard 1/1 judges 2 of 2 mutant(s):",
        "  pkg.sub:sub: 2",
        f"{GATED}: 2 mutant(s), 2 killed (0 by the memory cap), shard 1/1",
    ]
    assert asked == [["pkg/sub.py"]]
    assert ran == [(VENV, ["pkg.sub.x_sub__mutmut_1", "pkg.sub.x_sub__mutmut_2"])]


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(([DOUBLED], [["pkg/sub.py"]]), id="a function of no mutant"),
        pytest.param(([("tools/x.py", "Add.", "Add two.")], []), id="outside"),
        pytest.param(([LIMITED], []), id="a constant"),
        pytest.param(([], []), id="deleted"),
    ],
)
def test_a_change_that_holds_no_mutant_starts_no_run(
    row: tuple[list[Edit], list[list[str]]],
    gated: Callable[[list[Edit]], None],
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """None is generated where no function is touched, and none is judged.

    A file outside `source_paths`, a constant, a source file that is gone.
    """
    change, want = row
    ran = stand_in(monkeypatch, 0, "    pkg.add.x_add__mutmut_1: survived\n")
    asked = generates(monkeypatch, ["pkg.sub.x_sub__mutmut_1"])
    gated(change)
    if not change:
        Path("pkg/sub.py").unlink()
        track(Path.cwd())
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert judged_since(out) == [f"{GATED}: shard 1/1 holds none of the 0 mutant(s)"]
    assert (asked, ran) == (want, [])


def test_a_gate_run_that_failed_is_red_by_its_exit(
    gated: Callable[[list[Edit]], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Whatever its list holds: here the mutant, not judged."""
    stand_in(monkeypatch, 3, "    pkg.add.x_add__mutmut_1: not checked\n")
    generates(monkeypatch, EVERY)
    gated([ADDED])
    assert launcher.ended(lambda: mutants_python.main(["gate"])) == 1
    assert capfd.readouterr().err == f"{GATED}: mutmut run exited 3; see above\n"


def test_a_mutant_the_run_does_not_list_is_red_by_name(
    gated: Callable[[list[Edit]], None],
    finished: Finished,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Named to mutmut, and in no list of its run: never dropped in silence."""
    finished("    pkg.sub.x_sub__mutmut_1: killed\n", [])
    monkeypatch.setattr(mutants_python, "generated", lambda _venv, _sources: EVERY)
    gated([SUBBED])
    assert mutants_python.main(["gate"]) == 1
    name = "pkg.sub.x_sub__mutmut_2"
    assert capfd.readouterr().err == (
        f"test:python-mutants: mutants/pkg/sub.py.meta: the ending of {name} does not"
        " read: [Errno 2] No such file or directory: 'mutants/pkg/sub.py.meta'\n"
        "test:python-mutants: 1 mutant(s) not listed: an outcome that is not a kill\n"
        f"  {name}\n"
    )


def test_the_gate_starts_from_the_kept_mutants_and_judges_its_own(
    gated: Callable[[list[Edit]], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """What an earlier run left is there when mutmut starts, and as it was (#3310).

    Its list holds the other function's survivor, which nobody judges here.
    """
    ran = stand_in(
        monkeypatch, 0, LISTED.format(add="killed", sub="survived", double="no tests")
    )
    mutate = mutants_python.mutate
    kept = Path("mutants/pkg/sub.py.meta")
    seen: list[str] = []

    def starting(venv: str, tree: Path, named: list[str]) -> tuple[int, int]:
        seen.append(kept.read_text())
        return mutate(venv, tree, named)

    monkeypatch.setattr(mutants_python, "mutate", starting)
    generates(monkeypatch, EVERY)
    gated([ADDED])
    kept.parent.mkdir(parents=True)
    kept.write_text("another function's")
    assert launcher.ended(lambda: mutants_python.main(["gate"])) == 0
    out, err = capfd.readouterr()
    assert (seen, kept.read_text()) == (["another function's"], seen[0])
    assert ran == [(VENV, ["pkg.add.x_add__mutmut_1"])]
    assert (judged_since(out)[-1], err) == (
        f"{GATED}: 1 mutant(s), 1 killed (0 by the memory cap), shard 1/1",
        "",
    )


class Runs:
    """Mutmut's runs, each stood in: what it was named, and the map it met."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Start with none, and with no run to answer."""
        self.named: list[list[str]] = []
        self.on_a_map: list[bool] = []
        # Each run's exit and what the cap ended, and what its list says.
        self.answers: list[tuple[tuple[int, int], dict[str, str]]] = []
        monkeypatch.setattr(mutants_python, "ran", self.ran)

    def ran(self, venv: str, named: list[str]) -> mutants_python.Ran:
        """Answer a run, which leaves a map as mutmut's does.

        Returns:
            The run.

        """
        assert venv == VENV
        self.named.append(named)
        self.on_a_map.append(mutants_python.MAP.exists())
        mutants_python.MAP.parent.mkdir(exist_ok=True)
        mutants_python.MAP.write_text("{}")
        (status, capped), listed = self.answers.pop(0)
        return mutants_python.Ran(status, capped, listed)


@pytest.fixture
def twice(gated: Callable[[list[Edit]], None], monkeypatch: pytest.MonkeyPatch) -> Runs:
    """Touch a function of two mutants and one of one, over a kept map (#3310).

    Returns:
        The runs, still to be answered.

    """
    generates(monkeypatch, EVERY)
    gated([ADDED, SUBBED])
    mutants_python.MAP.parent.mkdir()
    mutants_python.MAP.write_text("{}")
    return Runs(monkeypatch)


ADD, SUB_1, SUB_2 = (EVERY[0], EVERY[2], EVERY[3])
WELL = (0, 0)


def test_what_a_kept_map_kills_is_run_once(
    twice: Runs, capfd: pytest.CaptureFixture[str]
) -> None:
    """A timeout is a kill, and the map is left there."""
    twice.answers = [(WELL, {ADD: "killed", SUB_1: "timeout", SUB_2: "killed"})]
    assert mutants_python.main(["gate"]) == 0
    assert (twice.named, twice.on_a_map) == ([[ADD, SUB_1, SUB_2]], [True])
    assert mutants_python.MAP.exists()
    assert judged_since(capfd.readouterr().out)[-2:] == [
        "  pkg.sub:sub: 2",
        f"{GATED}: 3 mutant(s), 3 killed (0 by the memory cap), shard 1/1",
    ]


def test_what_a_kept_map_does_not_kill_is_run_again_alone(
    twice: Runs, capfd: pytest.CaptureFixture[str]
) -> None:
    """On no map; the first run's kill stands, whatever the second lists for it."""
    twice.answers = [
        (WELL, {ADD: "killed", SUB_1: "no tests", SUB_2: "survived"}),
        (WELL, {ADD: "not checked", SUB_1: "killed", SUB_2: "killed"}),
    ]
    assert mutants_python.main(["gate"]) == 0
    assert twice.named == [[ADD, SUB_1, SUB_2], [SUB_1, SUB_2]]
    assert twice.on_a_map == [True, False]
    assert judged_since(capfd.readouterr().out)[-2:] == [
        f"{GATED}: 2 not killed on the kept map: running them on a new one",
        f"{GATED}: 3 mutant(s), 3 killed (0 by the memory cap), shard 1/1",
    ]


def test_what_neither_map_kills_is_red_as_the_second_run_found_it(
    twice: Runs, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`no tests` on the kept map, and a survivor on this tree's."""
    monkeypatch.setattr(mutants_python, "survivor", lambda _venv, _name: None)
    twice.answers = [
        (WELL, {ADD: "killed", SUB_1: "no tests", SUB_2: "killed"}),
        (WELL, {SUB_1: "survived"}),
    ]
    assert mutants_python.main(["gate"]) == 1
    out, err = capfd.readouterr()
    assert err == f"test:python-mutants: pkg.sub.sub: 1 mutant(s) survived\n  {SUB_1}\n"
    assert judged_since(out)[-1] == (
        f"{GATED}: 3 mutant(s), 2 killed (0 by the memory cap), shard 1/1"
    )


def test_a_map_the_first_run_made_is_not_made_again(
    twice: Runs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No entry was restored: what is not killed is red after the one run."""
    monkeypatch.setattr(mutants_python, "survivor", lambda _venv, _name: None)
    mutants_python.MAP.unlink()
    twice.answers = [(WELL, {ADD: "killed", SUB_1: "survived", SUB_2: "killed"})]
    assert mutants_python.main(["gate"]) == 1
    assert (len(twice.named), twice.on_a_map) == (1, [False])


@pytest.mark.parametrize(
    ("done", "said"),
    [
        ((3, 0), "exited 3"),
        ((137, 1), "exited 137; the memory cap ended a process of it"),
    ],
    ids=["failed", "capped"],
)
def test_a_second_run_that_did_not_end_well_is_refused(
    done: tuple[int, int], said: str, twice: Runs
) -> None:
    """As a first is, whatever its list says."""
    twice.answers = [
        (WELL, {ADD: "killed", SUB_1: "no tests", SUB_2: "killed"}),
        (done, {SUB_1: "killed"}),
    ]
    with pytest.raises(mutants_python.RunFailedError) as raised:
        mutants_python.main(["gate"])
    assert str(raised.value) == f"mutmut run {said}; see above"


def test_what_the_cap_killed_is_told_by_each_run(
    twice: Runs, capfd: pytest.CaptureFixture[str]
) -> None:
    """One the cap killed in the first run is not run again; nor is it lost."""
    Path("mutants/pkg").mkdir()
    Path("mutants/pkg/add.py.meta").write_text(coded({ADD: -9}))
    Path("mutants/pkg/sub.py.meta").write_text(coded({SUB_1: -9, SUB_2: None}))
    twice.answers = [
        ((0, 1), {ADD: "segfault", SUB_1: "no tests", SUB_2: "killed"}),
        ((0, 1), {SUB_1: "segfault"}),
    ]
    assert mutants_python.main(["gate"]) == 0
    assert twice.named[1] == [SUB_1]
    assert judged_since(capfd.readouterr().out)[-1] == (
        f"{GATED}: 3 mutant(s), 3 killed (2 by the memory cap), shard 1/1"
    )


def mutants_of(adds: int, subs: int) -> list[str]:
    """Name some mutants of `pkg.add`'s function and some of `pkg.sub`'s.

    Returns:
        The names, in the order mutmut lists them.

    """
    return [
        *(f"pkg.add.x_add__mutmut_{n}" for n in range(1, adds + 1)),
        *(f"pkg.sub.x_sub__mutmut_{n}" for n in range(1, subs + 1)),
    ]


def test_the_shards_share_out_the_mutants_and_not_the_functions(
    gated: Callable[[list[Edit]], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of 81 and 6 on four runners: each mutant once, no two apart by over one."""
    every = mutants_of(81, 6)
    ran = stand_in(monkeypatch, 0, "".join(f"    {name}: killed\n" for name in every))
    generates(monkeypatch, every)
    gated([ADDED, SUBBED])
    for k in range(1, 5):
        monkeypatch.setenv("MUTANTS_SHARD", f"{k}/4")
        assert launcher.ended(lambda: mutants_python.main(["gate"])) == 0
    shares = [named for _, named in ran]
    assert [len(share) for share in shares] == [22, 22, 22, 21]
    assert sorted(name for share in shares for name in share) == sorted(every)


def test_a_shard_says_how_many_of_each_function_it_judges(
    gated: Callable[[list[Edit]], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One function's mutants are on both shards, sorted by name."""
    every = mutants_of(3, 2)
    stand_in(monkeypatch, 0, "".join(f"    {name}: killed\n" for name in every))
    generates(monkeypatch, every[::-1])
    gated([ADDED, SUBBED])
    monkeypatch.setenv("MUTANTS_SHARD", "1/2")
    assert launcher.ended(lambda: mutants_python.main(["gate"])) == 0
    assert judged_since(capfd.readouterr().out) == [
        f"{GATED}: shard 1/2 judges 3 of 5 mutant(s):",
        "  pkg.add:add: 2",
        "  pkg.sub:sub: 1",
        f"{GATED}: 3 mutant(s), 3 killed (0 by the memory cap), shard 1/2",
    ]


def test_a_shard_past_the_last_mutant_starts_no_run(
    gated: Callable[[list[Edit]], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One mutant, and the second of two shards: green, by name."""
    ran = stand_in(monkeypatch, 0, "    pkg.add.x_add__mutmut_1: survived\n")
    generates(monkeypatch, EVERY)
    gated([ADDED])
    monkeypatch.setenv("MUTANTS_SHARD", "2/2")
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert judged_since(out) == [f"{GATED}: shard 2/2 holds none of the 1 mutant(s)"]
    assert ran == []


@pytest.mark.parametrize("mode", [["gate"], ["listing", "4"]], ids=["gate", "listing"])
def test_the_gate_skips_a_tree_that_adopts_nothing(
    mode: list[str],
    gated: Callable[[list[Edit]], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No section: skipped by name, and no base asked for."""
    gated([ADDED])
    Path("setup.cfg").write_text("")
    assert launcher.ended(lambda: mutants_python.main(mode)) == 0
    assert capfd.readouterr() == (f"{GATED}: {NO_SECTION.why}, skipped\n", "")


@pytest.mark.parametrize(
    "row",
    [
        pytest.param((0, 0), id="none"),
        pytest.param((6, 1), id="fewer than 20"),
        pytest.param((39, 1), id="short of a second 20"),
        pytest.param((40, 2), id="two 20s"),
        pytest.param((87, 4), id="the count"),
        pytest.param((500, 4), id="past the count"),
    ],
)
def test_the_listing_starts_a_runner_for_every_20_mutants(
    row: tuple[int, int],
    gated: Callable[[list[Edit]], None],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The plan's count at the most, and none for none; no mutant is run."""
    count, of = row
    ran = stand_in(monkeypatch, 0, "")
    generates(monkeypatch, mutants_of(count, 3))
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    gated([ADDED])
    assert mutants_python.main(["listing", "4"]) == 0
    assert judged_since(capfd.readouterr().out) == [
        f"{GATED}: {count} mutant(s) listed"
    ]
    assert output.read_text() == (
        f"count={count}\nshards={[*range(1, of + 1)]}\nof={of}\n"
    )
    assert ran == []


def test_the_listing_is_red_on_a_refused_pragma(
    gated: Callable[[list[Edit]], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """A change with no mutant still has its pragmas' form held: no runner is."""
    gated([("pkg/consts.py", "3", "3  # pragma: no mutate")])
    assert launcher.ended(lambda: mutants_python.main(["listing", "4"])) == 1
    assert "with no reason" in capfd.readouterr().err


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(([ADDED], 4), id="a function"),
        pytest.param(([ADDED, SUBBED, DOUBLED], 4), id="three functions"),
        pytest.param(([LIMITED], 0), id="a constant"),
        pytest.param(([("tests/test_add.py", "== 5", "== 5.0")], 0), id="a test"),
        pytest.param(([("setup.cfg", "tests/", "tests")], 0), id="the adoption"),
    ],
)
def test_the_runners_a_change_needs(
    row: tuple[list[Edit], int], gated: Callable[[list[Edit]], None]
) -> None:
    """The count, for the listing to cut, and none for no function (#3059)."""
    edits, want = row
    gated(edits)
    assert mutants_python.runners("refs/remotes/origin/main", 4) == want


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
    said = (
        f"argument mode: invalid choice: {mode!r}"
        " (choose from 'gate', 'listing', 'build')"
    )
    assert said in capfd.readouterr().err


# What the runs start from, made by the push (#3310).
@pytest.fixture
def filling(
    tmp_path: Path, mutants_leg: support.Enter, track: support.Track
) -> list[tuple[str, str]]:
    """Step into a package of three files, the first of them empty of functions.

    Returns:
        Each file and its text, in the order the leg takes them.

    """
    root = support.package_tree(
        tmp_path / "repo", "add", support.ADD, support.SHARED_TESTS, track=track
    )
    (root / "pkg" / "sub.py").write_text(support.SUB)
    track(root)
    mutants_leg(root)
    names = ("pkg/__init__.py", "pkg/add.py", "pkg/sub.py")
    return [(name, Path(name).read_text()) for name in names]


def makes(
    monkeypatch: pytest.MonkeyPatch, made: dict[str, list[str]]
) -> list[dict[str, str]]:
    """Stand the generation in: the mutants of each file it is given.

    Returns:
        Each generation's files, with their texts.

    """
    asked: list[dict[str, str]] = []

    def generated(venv: str, sources: dict[str, str]) -> list[str]:
        assert venv == VENV
        asked.append(sources)
        return [name for path in sources for name in made.get(path, [])]

    monkeypatch.setattr(mutants_python, "generated", generated)
    return asked


def test_the_build_names_mutmut_the_first_mutant_there_is(
    filling: list[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One file is asked about at a time, and none after the first that has one.

    The mutant's result is not read: it survived.
    """
    first = "pkg.add.x_add__mutmut_1"
    ran = stand_in(monkeypatch, 0, f"    {first}: survived\n")
    asked = makes(
        monkeypatch,
        {
            "pkg/add.py": [first, "pkg.add.x_add__mutmut_2"],
            "pkg/sub.py": ["pkg.sub.x_sub__mutmut_1"],
        },
    )
    assert mutants_python.main(["build"]) == 0
    assert [[*sources.items()] for sources in asked] == [
        [filling[0]],
        [filling[1]],
    ]
    assert ran == [(VENV, [first])]
    assert capfd.readouterr() == (f"{LABEL}: mutants/ is filled\n", "")


def test_the_build_skips_a_tree_that_adopts_nothing(
    filling: list[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """By name, and no mutant is asked for."""
    asked = makes(monkeypatch, {filling[1][0]: ["pkg.add.x_add__mutmut_1"]})
    Path("setup.cfg").write_text("")
    assert mutants_python.main(["build"]) == 0
    assert capfd.readouterr() == (f"{LABEL}: {NO_SECTION.why}, skipped\n", "")
    assert asked == []


@pytest.mark.parametrize(
    ("done", "said"),
    [
        ((3, 0), "exited 3"),
        ((0, 1), "exited 0; the memory cap ended a process of it"),
        ((137, 1), "exited 137; the memory cap ended a process of it"),
    ],
    ids=["failed", "a part of it capped", "capped"],
)
def test_a_build_that_did_not_end_well_is_refused(
    done: tuple[int, int],
    said: str,
    filling: list[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """So no entry is saved of it, nor any result that is the cap's."""
    makes(monkeypatch, {filling[1][0]: ["pkg.add.x_add__mutmut_1"]})
    monkeypatch.setattr(mutants_python, "mutate", lambda _venv, _tree, _named: done)
    with pytest.raises(findings.RefusedError) as raised:
        mutants_python.main(["build"])
    assert str(raised.value) == f"mutmut run {said}; see above"
    assert raised.value.subject == "python"


@pytest.mark.usefixtures("filling")
def test_a_build_with_no_pytest_is_refused_as_the_leg_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The leg is what lacks it, and nothing is generated."""
    asked = makes(monkeypatch, {})
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "git"))
    with pytest.raises(findings.RefusedError, match=r"^python3 missing ") as raised:
        mutants_python.main(["build"])
    assert (raised.value.subject, asked) == ("python", [])


def test_a_build_of_a_package_with_no_mutant_is_refused(
    filling: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """As the leg's own run is, once every file was asked about."""
    ran = stand_in(monkeypatch, 0, "")
    asked = makes(monkeypatch, {})
    with pytest.raises(findings.RefusedError) as raised:
        mutants_python.main(["build"])
    assert str(raised.value) == "mutmut generated no mutant"
    assert raised.value.subject == "python"
    assert (len(asked), ran) == (len(filling), [])
