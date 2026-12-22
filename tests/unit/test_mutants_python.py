"""`audit:mutants`' Python leg, called in process with mutmut stood in (#2177, #2706).

The leg's own decisions, each row asserting its exact words: a pragma
with no reason or a region form red before anything runs, every
refusal said at once with the missing pytest after them, a malformed
shard, a configuration that does not parse or names nothing to
mutate, the skip and the adoption output, a shard that holds no
module, and a run whose list names no mutant. How the leg starts
mutmut: `python -m mutmut` in the pytest environment, with no `-c` of
its own and nothing on its path, and `PYTEST_ADDOPTS` ending with the
belt's `-c` after a caller's value; a stale copy removed and nothing
written into the copy. The verdict and the readers of mutmut's names.
The rows that run the real mutmut are tests/repo/test_mutants_python.py's.
"""

import os
import shlex
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, mutants_python, pytest_run, shard
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable


@pytest.fixture
def leg(
    as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> support.Enter:
    """Step into a planted repository, as audit:mutants runs the leg.

    Returns:
        `support.mutants_leg`'s stepper.

    """
    return support.mutants_leg(as_task, monkeypatch)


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
    leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Before anything runs: the site, and why."""
    comment, message = row
    source = support.CALC.replace(
        "    return a + b\n", f"    return a + b  {comment}\n"
    )
    leg(support.package_tree(tmp_path, "calc", source, support.CALC_TESTS, track=track))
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
    leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every refusal before anything runs, in one run (#2500)."""
    (tmp_path / "mutants").mkdir()
    (tmp_path / "mutants" / "stale.txt").write_text("a copy\n")
    source = support.CALC.replace(
        "    return a + b\n", "    return a + b  # pragma: no mutate\n"
    )
    leg(support.package_tree(tmp_path, "calc", source, support.CALC_TESTS, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == 1
    assert err.endswith(
        "audit:mutants: python: a pragma above is refused; nothing was mutated\n"
        "audit:mutants: python: mutants/ is tracked; mutmut writes its copy there\n"
    )


def test_a_refusal_and_a_missing_pytest_are_both_said(
    tmp_path: Path,
    leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A refused tree still says the tool it lacks (#2500)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "mutants").mkdir()
    (repo / "mutants" / "stale.txt").write_text("a copy\n")
    leg(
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
    leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Mutmut exits 0 and lists nothing: red by its own finding.

    Real mutmut refuses a run with no mutant, so the run is a finished
    process with status 0 and empty output.
    """

    def finished(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["mutmut", *args], 0, "", "")

    monkeypatch.setattr(mutants_python, "mutmut", finished)
    leg(support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == 1
    assert err == "audit:mutants: python: mutmut generated no mutant\n"


@pytest.mark.parametrize("shard", ["0/2", "3/2", "x"])
def test_a_malformed_shard_is_red_with_the_readers_message(
    shard: str,
    tmp_path: Path,
    leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """0/n, k past n, not k/n: refused by belt/shard.py, nothing run."""
    leg(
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
    leg: support.Enter,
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
    leg(root, "1/2")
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
    "row",
    [
        pytest.param((support.MUTMUT_SETUP, "adopted=true\n"), id="a mutmut section"),
        pytest.param(("[metadata]\nname = x\n", "adopted=false\n"), id="none"),
    ],
)
def test_adopted_says_whether_the_section_is_tracked(
    row: tuple[str, str],
    tmp_path: Path,
    leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The adoption job's output: true only for a tracked [mutmut]."""
    setup, said = row
    leg(
        support.package_tree(
            tmp_path, "calc", support.CALC, support.CALC_TESTS, setup=setup, track=track
        )
    )
    status = mutants_python.main(["adopted"])
    out = capfd.readouterr().out
    assert status == 0
    assert out == said


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            ["plan"],
            (
                "belt mutants-python: error: argument mode: invalid choice: 'plan' "
                "(choose from 'adopted')"
            ),
            id='["plan"]',
        ),
    ],
)
def test_an_unknown_argument_is_a_usage_error(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only `adopted` is a verb: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        mutants_python.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt mutants-python "), err
    assert err.splitlines()[-1] == error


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


@pytest.mark.parametrize("argv", [[], ["adopted"]], ids=["the leg", "adopted"])
def test_a_setup_cfg_that_does_not_parse_is_red_by_name(
    argv: list[str],
    tmp_path: Path,
    leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The file named, then configparser's own words, in both commands."""
    setup = "[mutmut]\n[mutmut]\n"
    leg(
        support.package_tree(
            tmp_path, "calc", support.CALC, support.CALC_TESTS, setup=setup, track=track
        )
    )
    status = launcher.ended(lambda: mutants_python.main(argv))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == (
        "audit:mutants: python: setup.cfg does not parse: While reading from"
        " '<string>' [line  2]: section 'mutmut' already exists\n"
    )


def test_a_section_naming_no_source_paths_is_red(
    tmp_path: Path,
    leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing to mutate is refused by name, never a run of nothing."""
    setup = "[mutmut]\npytest_add_cli_args_test_selection = tests/\n"
    leg(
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
    leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing refused, and no pytest to run mutmut under: its remedy."""
    repo = tmp_path / "repo"
    repo.mkdir()
    leg(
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
    leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """pkg, pkg.__main__ and pkg.chain: 4/4 holds none, and nothing runs."""
    leg(support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track), "4/4")
    status = launcher.ended(lambda: mutants_python.main([]))
    assert (status, capfd.readouterr()) == (
        0,
        ("audit:mutants: python: shard 4/4 holds none of the 3 module(s)\n", ""),
    )
    tsv = (tmp_path / "summary" / "python.tsv").read_text()
    assert tsv == "4/4\t0\t0\t0\t0\tshard\n"
    assert not (tmp_path / "repo" / "mutants").exists()


def test_mutmut_runs_the_shards_modules_and_lists_every_mutant(
    tmp_path: Path,
    leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """2/2 of pkg, pkg.add and pkg.sub runs pkg.add's mutants alone.

    The list is every mutant mutmut generated, killed ones included.
    """
    called: list[tuple[str, ...]] = []

    def recorded(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        called.append(args)
        out = "    pkg.add.x_add__mutmut_1: killed\n"
        return subprocess.CompletedProcess(["mutmut", *args], 0, out, "")

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    root = support.package_tree(
        tmp_path / "repo", "add", support.ADD, support.SHARED_TESTS, track=track
    )
    (root / "pkg" / "sub.py").write_text(support.SUB)
    track(root)
    leg(root, "2/2")
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert called == [("run", "pkg.add.x*"), ("results", "--all", "true")]
    assert out == "audit:mutants: python: 1 mutant(s), 1 killed, shard 2/2\n"


def test_the_help_is_argparses(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--help` names the command, what it does and its one verb."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        mutants_python.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt mutants-python [-h] {adopted} ...\n\n"
            "Run this shard's Python mutants\n\n"
            "positional arguments:\n"
            "  {adopted}\n"
            "    adopted   print whether the tree adopted mutation\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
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


def test_the_leg_starts_mutmut_as_a_module_with_no_config_of_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`-m mutmut` and its arguments; no `-c`, no bootstrap, nothing on the path."""
    started: list[tuple[list[str], dict[str, str]]] = []

    def run(argv: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        env = options["env"]
        assert isinstance(env, dict)
        started.append((argv, env))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    mutants_python.mutmut("/venv/bin/python", "run", "pkg.add.x*")
    [(argv, env)] = started
    assert argv == ["/venv/bin/python", "-m", "mutmut", "run", "pkg.add.x*"]
    assert "PYTHONPATH" not in env
    assert env["PYTEST_ADDOPTS"] == shlex.join(["-c", str(pytest_run.CONFIG)])


def test_pytest_addopts_ends_with_the_belt_s_config_after_the_caller_s(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The caller's value first, each word kept, then `-c` and the belt's file."""
    started: list[dict[str, str]] = []

    def run(argv: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        env = options["env"]
        assert isinstance(env, dict)
        started.append(env)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("PYTEST_ADDOPTS", "-x --tb='line one'")
    mutants_python.mutmut("/venv/bin/python", "results", "--all", "true")
    config = shlex.quote(str(pytest_run.CONFIG))
    assert started[0]["PYTEST_ADDOPTS"] == f"-x '--tb=line one' -c {config}"
    assert started[0]["PYTEST_ADDOPTS"].endswith(f" -c {config}")
    assert started[0]["PATH"] == os.environ["PATH"]


def test_nothing_is_written_into_the_copy_and_a_stale_one_is_gone(
    tmp_path: Path,
    leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """When mutmut starts there is no `mutants/`: no `.git`, no stale copy."""
    seen: list[bool] = []

    def recorded(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        if args[0] == "run":
            seen.append(Path("mutants").exists())
        out = "    pkg.add.x_add__mutmut_1: killed\n"
        return subprocess.CompletedProcess(["mutmut", *args], 0, out, "")

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    root = support.package_tree(
        tmp_path / "repo", "add", support.ADD, support.SHARED_TESTS, track=track
    )
    (root / "mutants").mkdir()
    (root / "mutants" / "stale").write_text("")
    leg(root)
    status = launcher.ended(lambda: mutants_python.main([]))
    assert status == 0, capfd.readouterr().err
    assert seen == [False]
