"""`audit:mutants`' Python leg, called in process with mutmut stood in (#2177, #2706).

The leg's own decisions, each row asserting its exact words: a pragma
with no reason or a region form red before anything runs, every
refusal said at once with the missing pytest after them, a
configuration that does not parse or names nothing to mutate, the
skip and the adoption output, and a run whose list names no mutant.
How the leg starts mutmut: one `run` with no pattern, as
`python -m mutmut` in the pytest environment, with no `-c` of its own
and nothing on its path, and `PYTEST_ADDOPTS` ending with the belt's
`-c` after a caller's value; the weekly run's stale copy removed and
nothing written into it. The gate (#2698), on a planted history: the
mutants a change answers for, mutmut on the base before the head when
no state is kept, the base each event names and each refusal of it,
and the state's name. The verdict and the readers of mutmut's names.
The rows that run the real mutmut are tests/repo/test_mutants_python.py's.
"""

import os
import shlex
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import launcher, mutants_python, pytest_env, pytest_run
from tests.support import mutants_python as gated
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable


# The pytest environment's interpreter, stood in: every row that stands
# mutmut in records the interpreter the leg hands it.
VENV = "/planted/pytest/.venv/bin/python"


@pytest.fixture
def venv(monkeypatch: pytest.MonkeyPatch) -> str:
    """Stand the pytest environment in: its interpreter, never built.

    Returns:
        The interpreter the leg is handed.

    """
    monkeypatch.setattr(pytest_env, "python", lambda _label: VENV)
    return VENV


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


def test_no_configuration_skips_clean_by_name(
    tmp_path: Path,
    leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No [mutmut] tracked: 0, and the skip named."""
    root = support.package_tree(
        tmp_path / "repo",
        "calc",
        support.CALC,
        support.CALC_TESTS,
        setup="",
        track=track,
    )
    leg(root)
    status = launcher.ended(lambda: mutants_python.main([]))
    out = capfd.readouterr().out
    assert status == 0
    assert out == (
        "audit:mutants: python: no mutmut configuration tracked"
        " (setup.cfg [mutmut]), skipped\n"
    )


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
                "(choose from 'adopted', 'state', 'gate')"
            ),
            id='["plan"]',
        ),
    ],
)
def test_an_unknown_argument_is_a_usage_error(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only `adopted`, `state` and `gate` are verbs: argparse's exit 2 and its error."""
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


@pytest.mark.usefixtures("venv")
def test_mutmut_runs_every_mutant_and_lists_them(
    tmp_path: Path,
    leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One `mutmut run`, no pattern, in the pytest environment (#2698).

    The list is every mutant mutmut generated, killed ones included.
    """
    called: list[tuple[str, ...]] = []

    def recorded(venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        called.append((venv, *args))
        out = "    pkg.add.x_add__mutmut_1: killed\n"
        return subprocess.CompletedProcess(["mutmut", *args], 0, out, "")

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    root = support.package_tree(
        tmp_path / "repo", "add", support.ADD, support.SHARED_TESTS, track=track
    )
    (root / "pkg" / "sub.py").write_text(support.SUB)
    track(root)
    leg(root)
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert called == [(VENV, "run"), (VENV, "results", "--all", "true")]
    assert out == "audit:mutants: python: 1 mutant(s), 1 killed\n"


def test_the_help_is_argparses(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--help` names the command, what it does and its verbs."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        mutants_python.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt mutants-python [-h] {adopted,state,gate} ...\n\n"
            "Judge the Python mutants, weekly or in the gate\n\n"
            "positional arguments:\n"
            "  {adopted,state,gate}\n"
            "    adopted             print whether the tree adopted mutation\n"
            "    state               print what the base's state is named by\n"
            "    gate                judge what the change did\n\n"
            "options:\n"
            "  -h, --help            show this help message and exit\n"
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


def test_the_leg_starts_mutmut_as_a_module_with_no_config_of_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`-m mutmut` and its arguments; no `-c`, no bootstrap, nothing on the path."""
    started: list[tuple[list[str], dict[str, object]]] = []

    def run(argv: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        started.append((argv, options))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    mutants_python.mutmut("/venv/bin/python", "run")
    [(argv, options)] = started
    env = options.pop("env")
    assert isinstance(env, dict)
    assert argv == ["/venv/bin/python", "-m", "mutmut", "run"]
    assert options == {"capture_output": False, "text": True}
    assert "PYTHONPATH" not in env
    assert env["PYTEST_ADDOPTS"] == shlex.join(["-c", str(pytest_run.CONFIG)])


def test_pytest_addopts_ends_with_the_belt_s_config_after_the_caller_s(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The caller's value first, each word kept, then `-c` and the belt's file.

    A listing is read: its output is captured, as text.
    """
    started: list[dict[str, str]] = []

    def run(argv: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        env = options.pop("env")
        assert isinstance(env, dict)
        assert options == {"capture_output": True, "text": True}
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
    """The weekly run starts mutmut with no `mutants/`: none stale, none written."""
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


# The gate (#2698): what a change answers for, from the base's state.
SURVIVED = "survived"
KILL = "killed"
ELSEWHERE = "pkg.sub.x_sub__mutmut_1"


@pytest.mark.parametrize(
    ("before", "after", "judged"),
    [
        pytest.param(
            {gated.HELD: SURVIVED},
            {gated.HELD: SURVIVED},
            {gated.HELD: SURVIVED},
            id="a survivor in a module the diff holds is judged",
        ),
        pytest.param(
            {ELSEWHERE: SURVIVED},
            {ELSEWHERE: SURVIVED},
            {},
            id="a standing survivor elsewhere is not",
        ),
        pytest.param(
            {ELSEWHERE: KILL},
            {ELSEWHERE: SURVIVED},
            {ELSEWHERE: SURVIVED},
            id="a mutant the run let live elsewhere is judged",
        ),
        pytest.param(
            {},
            {ELSEWHERE: KILL},
            {ELSEWHERE: KILL},
            id="a mutant the state did not hold is judged",
        ),
    ],
)
def test_the_gate_judges_what_the_change_answers_for(
    before: dict[str, str], after: dict[str, str], judged: dict[str, str]
) -> None:
    """The diff holds pkg.add: its mutants, and whatever the run changed."""
    assert mutants_python.changed(before, after, {"pkg.add"}) == judged


class Pushed(NamedTuple):
    """A planted history the leg stands in: its root, base and head."""

    root: Path
    base: str
    head: str


@pytest.fixture
def pushed(tmp_path: Path, leg: support.Enter, track: support.Track) -> Pushed:
    """Plant a base on origin/main and a head that adds pkg/sub.py, and step in.

    Returns:
        The repository's root, and its base's and head's commits.

    """
    root = tmp_path / "repo"
    base, head = gated.history(root, track, {"pkg/sub.py": support.SUB})
    leg(root)
    return Pushed(root, base, head)


@pytest.mark.usefixtures("venv")
def test_with_no_state_mutmut_runs_on_the_base_before_the_head(
    pushed: Pushed,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No `mutants/` kept: the base's state is built first, then the head's run.

    The planted runner reads which commit is checked out at each run;
    the head is checked out again after the base's, and the listing
    before the head's run is the base's: pkg.add's mutant, unchanged,
    is not judged, and pkg.sub's, which the change adds, is.
    """
    runs: list[str] = []
    venvs: set[str] = set()

    def recorded(venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        venvs.add(venv)
        at = gated.git(pushed.root, "rev-parse", "HEAD")
        if args[0] == "run":
            runs.append(at)
            return subprocess.CompletedProcess(["mutmut", *args], 0, "", "")
        listing = f"    {gated.HELD}: killed\n"
        if at == pushed.head and runs == [pushed.base, pushed.head]:
            listing += f"    {gated.ADDED}: killed\n"
        return subprocess.CompletedProcess(["mutmut", *args], 0, listing, "")

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (runs, venvs) == ([pushed.base, pushed.head], {VENV})
    assert out == (
        "audit:mutants: python: no state kept; building it on the base"
        f" {pushed.base}\n"
        "audit:mutants: python: the change answers for 1 of 2 mutant(s)\n"
        f"  {gated.ADDED}: killed\n"
        "audit:mutants: python: 1 mutant(s), 1 killed\n"
    )


def listing(*mutants: tuple[str, str]) -> str:
    """Write `mutmut results --all true`'s lines for these mutants.

    Returns:
        The listing.

    """
    return "".join(f"    {name}: {status}\n" for name, status in mutants)


@pytest.mark.usefixtures("venv")
def test_a_module_the_change_holds_is_judged_by_the_diff_alone(
    pushed: Pushed,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A state kept, and no status changed: pkg/sub.py's mutant, and no other.

    The change adds pkg/sub.py, so pkg.sub is judged by the diff of the
    tree to its base alone; pkg.add's mutant, killed before and after,
    is not.
    """
    (pushed.root / "mutants").mkdir()
    kept = listing((gated.HELD, "killed"), (gated.ADDED, "killed"))

    def recorded(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["mutmut", *args], 0, kept, "")

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out == (
        "audit:mutants: python: the change answers for 1 of 2 mutant(s)\n"
        f"  {gated.ADDED}: killed\n"
        "audit:mutants: python: 1 mutant(s), 1 killed\n"
    )


@pytest.mark.usefixtures("venv")
def test_a_base_that_cannot_be_checked_out_is_refused(
    pushed: Pushed,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A local edit to a file the base lacks: git's refusal, and mutmut never runs."""
    (pushed.root / "pkg" / "sub.py").write_text(support.SUB + "# edited\n")
    ran: list[str] = []

    def recorded(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        ran.append(args[0])
        return subprocess.CompletedProcess(["mutmut", *args], 0, "", "")

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    assert launcher.ended(lambda: mutants_python.main(["gate"])) == 1
    assert ran == []
    assert capfd.readouterr().err.startswith(
        f"audit:mutants: python: the base {pushed.base} cannot be checked out: error: "
    )


@pytest.mark.usefixtures("venv")
def test_a_head_that_cannot_be_checked_out_again_is_refused(
    pushed: Pushed,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The base's run leaves a file the head tracks: git's refusal, after it."""

    def recorded(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        (pushed.root / "pkg" / "sub.py").write_text("# left by the run\n")
        return subprocess.CompletedProcess(
            ["mutmut", *args], 0, listing((gated.HELD, "killed")), ""
        )

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    assert launcher.ended(lambda: mutants_python.main(["gate"])) == 1
    assert gated.git(pushed.root, "rev-parse", "HEAD") == pushed.base
    assert capfd.readouterr().err.startswith(
        "audit:mutants: python: the head cannot be checked out again: error: "
    )


@pytest.mark.usefixtures("venv")
def test_a_failed_mutmut_run_is_red_by_its_exit(
    tmp_path: Path,
    leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Mutmut's run exits 1: its exit, whatever it would list."""

    def recorded(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        out = listing((gated.HELD, "killed"))
        return subprocess.CompletedProcess(["mutmut", *args], 1, out, "")

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    leg(support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track))
    assert launcher.ended(lambda: mutants_python.main([])) == 1
    assert capfd.readouterr() == (
        "",
        "audit:mutants: python: mutmut run exited 1; see above\n",
    )


@pytest.mark.usefixtures("venv")
def test_a_survivor_reds_the_leg_by_its_function(
    tmp_path: Path,
    leg: support.Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One survivor among the list: its finding, and the leg's exit 1."""
    kept = listing(
        ("pkg.chain.x_total__mutmut_1", "killed"),
        ("pkg.chain.x_total__mutmut_2", "survived"),
    )

    def recorded(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["mutmut", *args], 0, kept, "")

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    leg(support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track))
    assert launcher.ended(lambda: mutants_python.main([])) == 1
    assert capfd.readouterr() == (
        "audit:mutants: python: 2 mutant(s), 1 killed\n",
        (
            "audit:mutants: pkg.chain.total: 1 mutant(s) survived\n"
            "  pkg.chain.x_total__mutmut_2\n"
        ),
    )


@pytest.mark.parametrize("event", ["merge_group", "push", ""])
def test_the_base_is_the_events_own(
    event: str, pushed: Pushed, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A group's base_sha, a push's before, else where HEAD left origin/main.

    The event names the base short; the leg names it whole.
    """
    base, head = pushed.base, pushed.head
    named: dict[str, dict[str, object]] = {
        "merge_group": {
            "merge_group": {"base_sha": base[:12], "head_sha": head, "head_ref": "x"}
        },
        "push": {"before": base[:12], "after": head},
    }
    if event:
        # origin/main moved on: only the event names the base.
        gated.git(pushed.root, "update-ref", "refs/remotes/origin/main", head)
        gated.evented(monkeypatch, tmp_path, event, named[event])
    assert mutants_python.base() == base


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            (
                {"after": "b" * 40},
                (
                    "::error::audit:mutants: the event in {path} has no before,"
                    " so the push's base is unknown"
                ),
            ),
            id="no before",
        ),
        pytest.param(
            (
                {"before": "a" * 40},
                (
                    f"audit:mutants: python: the base commit {'a' * 40} is not"
                    " in the checkout"
                ),
            ),
            id="not in the checkout",
        ),
    ],
)
@pytest.mark.usefixtures("pushed")
def test_a_push_with_no_base_to_read_is_refused(
    row: tuple[dict[str, object], str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The event's refusal, or a base the checkout lacks: red, by name."""
    event, said = row
    path = gated.evented(monkeypatch, tmp_path, "push", event)
    assert launcher.ended(lambda: mutants_python.main(["gate"])) == 1
    assert capfd.readouterr().err.startswith(said.format(path=path) + "\n")


def test_a_clone_with_no_origin_main_has_no_base(
    pushed: Pushed, capfd: pytest.CaptureFixture[str]
) -> None:
    """No origin/main to have left: refused, in git's words."""
    gated.git(pushed.root, "update-ref", "-d", "refs/remotes/origin/main")
    assert launcher.ended(lambda: mutants_python.main(["gate"])) == 1
    assert capfd.readouterr().err.startswith(
        "audit:mutants: python: HEAD has no merge base with origin/main, so the"
        " change has no base to be measured from: fatal: Not a valid object name"
        " origin/main\n"
    )


def test_the_state_is_named_by_the_environment_then_the_base(
    pushed: Pushed, capfd: pytest.CaptureFixture[str]
) -> None:
    """`state`: the pytest environment's key, then the base, for GITHUB_OUTPUT."""
    assert mutants_python.main(["state"]) == 0
    key = pytest_env.key("audit:mutants: python")
    assert capfd.readouterr() == (f"environment={key}\nbase={pushed.base}\n", "")


@pytest.mark.usefixtures("pushed")
def test_a_state_with_no_python_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No `python3`: no key, said with its remedy, and nothing printed."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(support.tool("git"))
    monkeypatch.setenv("PATH", str(bin_dir))
    assert launcher.ended(lambda: mutants_python.main(["state"])) == 1
    assert capfd.readouterr() == (
        "",
        (
            "audit:mutants: python: python3 missing — the pytest environment is"
            " built on the belt's python pin; run: mise install\n"
        ),
    )


@pytest.mark.usefixtures("pushed")
def test_a_state_with_no_base_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A push whose event names no base: its finding, and nothing printed."""
    path = gated.evented(monkeypatch, tmp_path, "push", {})
    assert launcher.ended(lambda: mutants_python.main(["state"])) == 1
    assert capfd.readouterr() == (
        "",
        (
            f"::error::audit:mutants: the event in {path} has no before,"
            " so the push's base is unknown\n"
        ),
    )
