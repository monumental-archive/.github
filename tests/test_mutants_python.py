"""`audit:mutants`' Python leg: mutmut on a fixture package (#2177).

The leg is called in process (`belt mutants-python`); it runs the real
mutmut, the belt's pin, on a planted repository: a package, its tests
and mutmut's own `[mutmut]` section. Each row asserts the leg's exact
words: a survivor red by its module and function, a mutant no test
reaches red by name, a timeout green and counted killed, a pragma with
no reason or a region form red. The gate rows run it as ci.yml's job
does (`gate`), on a planted history: the mutants a change answers
for, and with no state kept, mutmut on the base before the head
(#2698). One fixture
repository reaches its package in process, in a child, as source and
through `git ls-files`: named by asking git, as the canon's suite does,
or from the test file's place, its tree is mutmut's copy and the leg
judges it, its child row marked `belt_child` and left out; unmarked,
the child cannot import the rewritten package and the run is red
(#2696). A row that reads the package's source as text reads git's
index, which holds it as written; read from the copy's file, it reads
mutmut's rewrite and the run is red.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypedDict, Unpack

import pytest

from belt import findings, launcher, mutants_python, pytest_env
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "audit:mutants"
RED, USAGE = 1, 2
SETUP = "[mutmut]\nsource_paths = pkg/\npytest_add_cli_args_test_selection = tests/\n"
CALC = '''"""A fixture module."""


def add(a: int, b: int) -> int:
    """Add."""
    return a + b


def untested(a: int) -> int:
    """Nothing calls this in process."""
    return a * 2


def weak(a: int) -> bool:
    """Called, and its answer never checked."""
    return a > 0
'''
CALC_TESTS = """from pkg import calc


def test_add() -> None:
    assert calc.add(2, 3) == 5


def test_weak() -> None:
    calc.weak(5)
"""
SPIN = '''"""A loop whose mutant never ends."""


def spin(n: int) -> int:
    """Count to n."""
    i = 0
    while i < n:
        i += 1
    return i
'''
SPIN_TESTS = """from pkg import spin


def test_spin() -> None:
    assert spin.spin(0) == 0
    assert spin.spin(3) == 3
"""


ADD = '''"""Addition."""


def add(a: int, b: int) -> int:
    """Add."""
    return a + b
'''
SUB = '''"""Subtraction."""


def sub(a: int, b: int) -> int:
    """Subtract, and one more."""
    return a - b - 1
'''
SHARED_TESTS = """from pkg import add, sub


def test_add() -> None:
    assert add.add(2, 3) == 5


def test_sub() -> None:
    assert sub.sub(3, 2) == 0
"""
CORE = '''"""A fixture module: one function called, one only run."""


def add(a: int, b: int) -> int:
    """Add."""
    return a + b


def shout(word: str) -> str:
    """Only a child process calls this."""
    return word.upper()
'''
# The canon suite's shape (tests/support.py): its tree named by ROOT, a
# row that calls the package, one that runs it in a child under
# ORG_PYTHON (marked as `mark` says), one that reads its source and one
# that asks git.
SHAPED_TESTS = """import os
import subprocess
from pathlib import Path

import pytest

from pkg import core

PATH = {{"PATH": os.environ["PATH"]}}
ROOT = {root}
CHILD = (
    "import sys; sys.path.insert(0, sys.argv[1]);"
    " from pkg import core; print(core.shout('a'))"
)


def test_add() -> None:
    assert core.add(2, 3) == 5


{mark}def test_a_child_runs_the_package() -> None:
    ran = subprocess.run(
        [os.environ["ORG_PYTHON"], "-I", "-c", CHILD, str(ROOT)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert ran.stdout == "A\\n"


def test_its_source_is_read() -> None:
    assert "def shout(" in (ROOT / "pkg" / "core.py").read_text()


def test_the_tree_tracks_its_module() -> None:
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--", "pkg/"],
        env=PATH,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\\0")
    assert "pkg/core.py" in listed
"""
ASKED_OF_GIT = """Path(
    subprocess.run(
        ["git", "-C", str(Path(__file__).parent), "rev-parse", "--show-toplevel"],
        env=PATH,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
)"""
FROM_THE_FILE = "Path(__file__).resolve().parent.parent"
MARKED = "@pytest.mark.belt_child\n"
# A suite that reads its package's source as text, through `read`.
SOURCE_TESTS = """import os
import subprocess
from pathlib import Path

from pkg import add

ROOT = Path(__file__).resolve().parent.parent


def test_add() -> None:
    assert add.add(2, 3) == 5


def test_its_source_is_as_written() -> None:
    assert "mutmut" not in {read}
"""
FROM_THE_INDEX = """subprocess.run(
        ["git", "-C", str(ROOT), "show", ":pkg/add.py"],
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    ).stdout"""
FROM_THE_TREE = '(ROOT / "pkg" / "add.py").read_text()'
# A row marked as starting the belt as a child, red if it ever runs.
CHILD_MARKED_TESTS = """import pytest

from pkg import add


def test_add() -> None:
    assert add.add(2, 3) == 5


@pytest.mark.belt_child
def test_a_child() -> None:
    raise AssertionError
"""


# A repository's tests that import the belt's typed fixture, the one
# line typed_pytest.py promises (#2401).
TYPED_TESTS = """from belt.testing.typed_pytest import fixture
from pkg import add


@fixture
def two() -> int:
    return 2


def test_add(two: int) -> None:
    assert add.add(two, 3) == 5
"""
# The canon's shape: the package mutated is `belt` itself, so the tree
# the belt sits in must not come before the copy.
BELT_TESTS = """from belt import add


def test_add() -> None:
    assert add.add(2, 3) == 5
"""
BELT_SETUP = SETUP.replace("pkg/", "belt/")


class Planting(TypedDict, total=False):
    """What a row plants beside its module, each with its default."""

    setup: str
    package: str


def plant(
    root: Path,
    module: str,
    source: str,
    tests: str,
    *,
    track: support.Track,
    **options: Unpack[Planting],
) -> Path:
    """Plant a repository: a package, its tests and its mutmut section.

    Returns:
        The repository's root.

    """
    setup = options.get("setup", SETUP)
    package = root / options.get("package", "pkg")
    package.mkdir(parents=True)
    (root / "tests").mkdir()
    (package / "__init__.py").write_text('"""A package."""\n')
    (package / f"{module}.py").write_text(source)
    (root / "tests" / f"test_{module}.py").write_text(tests)
    if setup:
        (root / "setup.cfg").write_text(setup)
    track(root)
    return root


class Enter(Protocol):
    """Step into a planted repository."""

    def __call__(self, root: Path) -> None:
        """Step in."""


@fixture
def leg(as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch) -> Enter:
    """Step into a planted repository, as audit:mutants runs the leg.

    No event: the suite's own run may be a workflow's, and a gate row
    measures from origin/main.

    Returns:
        A function that steps into the root.

    """
    as_task(TASK)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)

    def enter(root: Path) -> None:
        monkeypatch.chdir(root)

    return enter


def test_a_survivor_is_red_by_module_and_function_and_no_tests_by_name(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The real mutmut: `weak`'s survivors and `untested`'s mutants, named."""
    leg(plant(tmp_path, "calc", CALC, CALC_TESTS, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == RED
    assert (
        "audit:mutants: pkg.calc.weak: 2 mutant(s) survived\n"
        "  pkg.calc.x_weak__mutmut_1\n"
        "  pkg.calc.x_weak__mutmut_2\n"
        "audit:mutants: 2 mutant(s) no tests: no test reaches them in process\n"
        "  pkg.calc.x_untested__mutmut_1\n"
        "  pkg.calc.x_untested__mutmut_2\n"
    ) in err
    assert out.endswith("audit:mutants: python: 5 mutant(s), 1 killed\n")


def test_a_timeout_is_green_and_counted_killed(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`i += 1` made `i -= 1` or `i = 1` never ends: the suite noticed, killed."""
    leg(plant(tmp_path / "repo", "spin", SPIN, SPIN_TESTS, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith("audit:mutants: python: 6 mutant(s), 6 killed\n")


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
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Before anything runs: the site, and why."""
    comment, message = row
    source = CALC.replace("    return a + b\n", f"    return a + b  {comment}\n")
    leg(plant(tmp_path, "calc", source, CALC_TESTS, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == RED
    assert err == (
        f"audit:mutants: pkg/calc.py:6: {message}\n"
        "  an exclusion records a mutant the suite cannot kill; say why at the site\n"
        "audit:mutants: python: a pragma above is refused; nothing was mutated\n"
    )


def test_a_refused_pragma_and_a_tracked_copy_are_both_said(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every refusal before anything runs, in one run (#2500)."""
    (tmp_path / "mutants").mkdir()
    (tmp_path / "mutants" / "stale.txt").write_text("a copy\n")
    source = CALC.replace(
        "    return a + b\n", "    return a + b  # pragma: no mutate\n"
    )
    leg(plant(tmp_path, "calc", source, CALC_TESTS, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == RED
    assert err.endswith(
        "audit:mutants: python: a pragma above is refused; nothing was mutated\n"
        "audit:mutants: python: mutants/ is tracked; mutmut writes its copy there\n"
    )


def test_a_refusal_and_a_missing_pytest_are_both_said(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A refused tree still says the tool it lacks (#2500)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "mutants").mkdir()
    (repo / "mutants" / "stale.txt").write_text("a copy\n")
    leg(plant(repo, "calc", CALC, CALC_TESTS, track=track))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(support.tool("git"))
    monkeypatch.setenv("PATH", str(bin_dir))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == RED
    assert err == (
        "audit:mutants: python: mutants/ is tracked; mutmut writes its copy there\n"
        "audit:mutants: python: python3 missing — the pytest environment is"
        " built on the belt's python pin; run: mise install\n"
    )


# The ledger's verifier's shape (#2405): a docstring `__init__.py`, a
# function-free `__main__.py` and one module with a function, so the
# modules pkg, pkg.__main__ and pkg.chain hold mutants in pkg.chain only.
MAIN = '''"""Run the package: statements, no function."""

import sys

from pkg import chain

sys.exit(chain.total(1, 2) - 3)
'''
CHAIN = '''"""A chain."""


def total(a: int, b: int) -> int:
    """Add."""
    return a + b
'''
CHAIN_TESTS = """from pkg import chain


def test_total() -> None:
    assert chain.total(2, 3) == 5
"""
BASELINE_RED = (
    CHAIN_TESTS
    + """

def test_red_at_the_baseline() -> None:
    assert chain.total(2, 3) == 6
"""
)


def planted_chain(root: Path, tests: str, track: support.Track) -> Path:
    """Plant the verifier's shape, with these tests.

    Returns:
        The repository's root.

    """
    plant(root, "chain", CHAIN, tests, track=track)
    (root / "pkg" / "__main__.py").write_text(MAIN)
    track(root)
    return root


def test_a_failed_run_is_red_by_its_exit(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A test fails at mutmut's baseline: the run's exit, whatever it listed."""
    leg(planted_chain(tmp_path / "repo", BASELINE_RED, track))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == RED
    assert err.endswith("audit:mutants: python: mutmut run exited 1; see above\n")


def test_a_package_with_no_mutant_is_red(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every module function-free: mutmut lists nothing, so nothing holds one."""
    tests = "import pkg\n\n\ndef test_imports() -> None:\n    assert pkg\n"
    leg(plant(tmp_path, "__main__", "import sys\n\nsys.exit(0)\n", tests, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == RED
    assert err.endswith("audit:mutants: python: mutmut run exited 1; see above\n")


def test_a_clean_run_that_lists_no_mutant_is_red(
    tmp_path: Path,
    leg: Enter,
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
    leg(planted_chain(tmp_path / "repo", CHAIN_TESTS, track))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == RED
    assert err == "audit:mutants: python: mutmut generated no mutant\n"


@pytest.mark.parametrize("root", [ASKED_OF_GIT, FROM_THE_FILE])
def test_a_suite_is_judged_in_the_copy_whichever_way_it_names_it(
    root: str,
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One tree: the source and git read the copy; the marked child is left out.

    `add`'s mutant is killed in process; `shout` only the child runs, so
    its mutants are `no tests`, red by name.
    """
    tests = SHAPED_TESTS.format(root=root, mark=MARKED)
    leg(plant(tmp_path / "repo", "core", CORE, tests, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == RED
    assert (
        "audit:mutants: 1 mutant(s) no tests: no test reaches them in process\n"
        "  pkg.core.x_shout__mutmut_1\n"
    ) in err
    assert "pkg.core.x_add" not in err
    assert out.endswith("audit:mutants: python: 2 mutant(s), 1 killed\n")


def test_an_unmarked_row_that_starts_a_child_is_red(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Unmarked, the child cannot import the rewritten package: the baseline is red."""
    tests = SHAPED_TESTS.format(root=ASKED_OF_GIT, mark="")
    leg(plant(tmp_path / "repo", "core", CORE, tests, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == RED
    assert err.endswith("audit:mutants: python: mutmut run exited 1; see above\n")


def test_a_row_that_reads_the_source_from_the_index_reads_it_as_written(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The copy answers git: its index holds the text, not mutmut's rewrite."""
    tests = SOURCE_TESTS.replace("{read}", FROM_THE_INDEX)
    leg(plant(tmp_path / "repo", "add", ADD, tests, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith("audit:mutants: python: 1 mutant(s), 1 killed\n")


def test_a_row_that_reads_the_source_from_the_tree_is_red(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The file in the copy is mutmut's rewrite: the baseline is red."""
    tests = SOURCE_TESTS.replace("{read}", FROM_THE_TREE)
    leg(plant(tmp_path / "repo", "add", ADD, tests, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == RED
    assert err.endswith("audit:mutants: python: mutmut run exited 1; see above\n")


def test_mutmuts_pytest_runs_leave_out_a_row_marked_belt_child(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The pytest mutmut runs takes `-m 'not belt_child'`: the red row never runs."""
    leg(plant(tmp_path / "repo", "add", ADD, CHILD_MARKED_TESTS, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith("audit:mutants: python: 1 mutant(s), 1 killed\n")


def test_the_copy_answers_git_before_mutmut_starts(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`mutants/.git` names the repository's git directory, and a stale copy is gone."""
    pointed: list[str] = []

    def recorded(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        if args[0] == "run":
            pointed.extend(str(p) for p in Path("mutants").iterdir())
            pointed.append(Path("mutants/.git").read_text())
        out = "    pkg.add.x_add__mutmut_1: killed\n"
        return subprocess.CompletedProcess(["mutmut", *args], 0, out, "")

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    root = plant(tmp_path / "repo", "add", ADD, SHARED_TESTS, track=track)
    (root / "mutants").mkdir()
    (root / "mutants" / "stale").write_text("")
    leg(root)
    status = launcher.ended(lambda: mutants_python.main([]))
    assert status == 0, capfd.readouterr().err
    assert pointed == ["mutants/.git", f"gitdir: {(root / '.git').resolve()}\n"]


def test_tests_that_import_the_belts_typed_fixture_are_judged(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The tree the belt sits in is on mutmut's path: no `no tests`, a kill."""
    leg(plant(tmp_path / "repo", "add", ADD, TYPED_TESTS, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert "no tests" not in err
    assert out.endswith("audit:mutants: python: 1 mutant(s), 1 killed\n")


def test_a_mutated_package_named_belt_is_imported_from_the_copy(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon's shape: the tree is at the end, so `mutants/` wins.

    Ahead of the copy, `belt` would be the tree's, which has no `add`:
    the baseline would fail and nothing would be killed.
    """
    planted = plant(
        tmp_path / "repo",
        "add",
        ADD,
        BELT_TESTS,
        track=track,
        setup=BELT_SETUP,
        package="belt",
    )
    leg(planted)
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith("audit:mutants: python: 1 mutant(s), 1 killed\n")


def test_no_configuration_skips_clean_by_name(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No [mutmut] tracked: 0, and the skip named."""
    root = plant(tmp_path / "repo", "calc", CALC, CALC_TESTS, setup="", track=track)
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
        pytest.param((SETUP, "adopted=true\n"), id="a mutmut section"),
        pytest.param(("[metadata]\nname = x\n", "adopted=false\n"), id="none"),
    ],
)
def test_adopted_says_whether_the_section_is_tracked(
    row: tuple[str, str],
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The adoption job's output: true only for a tracked [mutmut]."""
    setup, said = row
    leg(plant(tmp_path, "calc", CALC, CALC_TESTS, setup=setup, track=track))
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
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The file named, then configparser's own words, in both commands."""
    setup = "[mutmut]\n[mutmut]\n"
    leg(plant(tmp_path, "calc", CALC, CALC_TESTS, setup=setup, track=track))
    status = mutants_python.main(argv)
    out, err = capfd.readouterr()
    assert (status, out) == (RED, "")
    assert err == (
        "audit:mutants: python: setup.cfg does not parse: While reading from"
        " '<string>' [line  2]: section 'mutmut' already exists\n"
    )


def test_a_section_naming_no_source_paths_is_red(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing to mutate is refused by name, never a run of nothing."""
    setup = "[mutmut]\npytest_add_cli_args_test_selection = tests/\n"
    leg(plant(tmp_path, "calc", CALC, CALC_TESTS, setup=setup, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    assert (status, capfd.readouterr()) == (
        RED,
        ("", "audit:mutants: python: setup.cfg [mutmut] names no source_paths\n"),
    )


def test_an_adopted_tree_with_no_pytest_is_red_by_name(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing refused, and no pytest to run mutmut under: its remedy."""
    repo = tmp_path / "repo"
    repo.mkdir()
    leg(plant(repo, "calc", CALC, CALC_TESTS, track=track))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(support.tool("git"))
    monkeypatch.setenv("PATH", str(bin_dir))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert (status, out) == (RED, "")
    assert err == (
        "audit:mutants: python: python3 missing — the pytest environment is"
        " built on the belt's python pin; run: mise install\n"
    )


def test_mutmut_runs_every_mutant_and_lists_them(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One `mutmut run`, no pattern: mutmut decides what to run (#2698).

    The list is every mutant mutmut generated, killed ones included.
    """
    called: list[tuple[str, ...]] = []

    def recorded(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        called.append(args)
        out = "    pkg.add.x_add__mutmut_1: killed\n"
        return subprocess.CompletedProcess(["mutmut", *args], 0, out, "")

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    root = plant(tmp_path / "repo", "add", ADD, SHARED_TESTS, track=track)
    (root / "pkg" / "sub.py").write_text(SUB)
    track(root)
    leg(root)
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert called == [("run",), ("results", "--all", "true")]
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


# The gate (#2698): what a change answers for, from the base's state.
SURVIVED = "survived"
KILL = "killed"
HELD = "pkg.add.x_add__mutmut_1"
ELSEWHERE = "pkg.sub.x_sub__mutmut_1"


@pytest.mark.parametrize(
    ("before", "after", "judged"),
    [
        pytest.param(
            {HELD: SURVIVED},
            {HELD: SURVIVED},
            {HELD: SURVIVED},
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


def committed(root: Path, subject: str) -> str:
    """Commit everything in the planted repository.

    Returns:
        The commit's id.

    """
    steps: tuple[tuple[str, ...], ...] = (
        ("add", "-A"),
        ("-c", "commit.gpgsign=false", "commit", "-q", "-m", subject),
    )
    for args in steps:
        subprocess.run(
            ["git", "-C", str(root), *args],
            env=support.environment(),
            capture_output=True,
            check=True,
        )
    return subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


ADD_TESTS = """from pkg import add


def test_add() -> None:
    assert add.add(2, 3) == 5
"""


def history(root: Path, track: support.Track, head: dict[str, str]) -> tuple[str, str]:
    """Plant a base, pkg.add, on origin/main, and a head that adds files.

    Returns:
        The base's and the head's commits.

    """
    plant(root, "add", ADD, ADD_TESTS, track=track)
    base = committed(root, "base")
    subprocess.run(
        ["git", "-C", str(root), "update-ref", "refs/remotes/origin/main", base],
        check=True,
    )
    for path, text in head.items():
        (root / path).write_text(text)
    return base, committed(root, "head")


def test_with_no_state_mutmut_runs_on_the_base_before_the_head(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No `mutants/` kept: the base's state is built first, then the head's run.

    The planted runner reads which commit is checked out at each run;
    the head is checked out again after the base's, and the listing
    before the head's run is the base's: pkg.add's mutant, unchanged,
    is not judged, and pkg.sub's, which the change adds, is.
    """
    root = tmp_path / "repo"
    base, head = history(root, track, {"pkg/sub.py": SUB})
    runs: list[str] = []
    added = "pkg.sub.x_sub__mutmut_1"

    def recorded(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        at = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        if args[0] == "run":
            runs.append(at)
            return subprocess.CompletedProcess(["mutmut", *args], 0, "", "")
        listing = f"    {HELD}: killed\n"
        if at == head and runs == [base, head]:
            listing += f"    {added}: killed\n"
        return subprocess.CompletedProcess(["mutmut", *args], 0, listing, "")

    monkeypatch.setattr(mutants_python, "mutmut", recorded)
    leg(root)
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert runs == [base, head]
    assert out == (
        f"audit:mutants: python: no state kept; building it on the base {base}\n"
        "audit:mutants: python: the change answers for 1 of 2 mutant(s)\n"
        f"  {added}: killed\n"
        "audit:mutants: python: 1 mutant(s), 1 killed\n"
    )


def test_the_gate_names_the_survivors_a_change_brings(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The real mutmut, twice: the base's state, then the head's calc module.

    pkg.add's one mutant is killed on the base and left alone; the head's
    pkg.calc brings `weak`'s survivors and `untested`'s mutants, red by
    name.
    """
    root = tmp_path / "repo"
    history(root, track, {"pkg/calc.py": CALC, "tests/test_calc.py": CALC_TESTS})
    leg(root)
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert status == RED
    assert "audit:mutants: python: the change answers for 5 of 6 mutant(s)\n" in out
    assert HELD not in out
    assert (
        "audit:mutants: pkg.calc.weak: 2 mutant(s) survived\n"
        "  pkg.calc.x_weak__mutmut_1\n"
        "  pkg.calc.x_weak__mutmut_2\n"
        "audit:mutants: 2 mutant(s) no tests: no test reaches them in process\n"
        "  pkg.calc.x_untested__mutmut_1\n"
        "  pkg.calc.x_untested__mutmut_2\n"
    ) in err
    assert out.endswith("audit:mutants: python: 5 mutant(s), 1 killed\n")


def evented(
    monkeypatch: pytest.MonkeyPatch, where: Path, name: str, event: dict[str, object]
) -> None:
    """Name the event the run is, and write its file, as the runner does."""
    path = where / "event.json"
    path.write_text(json.dumps(event))
    monkeypatch.setenv("GITHUB_EVENT_NAME", name)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))


@pytest.mark.parametrize("event", ["merge_group", "push", ""])
def test_the_base_is_the_events_own(
    event: str,
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A group's base_sha, a push's before, else where HEAD left origin/main.

    The event names the base short; the leg names it whole.
    """
    root = tmp_path / "repo"
    base, head = history(root, track, {"pkg/sub.py": SUB})
    leg(root)
    named: dict[str, dict[str, object]] = {
        "merge_group": {
            "merge_group": {"base_sha": base[:12], "head_sha": head, "head_ref": "x"}
        },
        "push": {"before": base[:12], "after": head},
    }
    if event:
        evented(monkeypatch, tmp_path, event, named[event])
    assert mutants_python.base() == base


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            (
                {"after": "b" * 40},
                "the event in {path} has no before, so the push's base is unknown",
            ),
            id="no before",
        ),
        pytest.param(
            (
                {"before": "a" * 40},
                f"the base commit {'a' * 40} is not in the checkout",
            ),
            id="not in the checkout",
        ),
    ],
)
def test_a_push_with_no_base_to_read_is_refused(
    row: tuple[dict[str, object], str],
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The event's refusal, or a base the checkout lacks: refused, by name."""
    event, said = row
    root = tmp_path / "repo"
    history(root, track, {"pkg/sub.py": SUB})
    leg(root)
    evented(monkeypatch, tmp_path, "push", event)
    with pytest.raises(findings.RefusedError) as refused:
        mutants_python.base()
    assert str(refused.value) == said.format(path=tmp_path / "event.json")
    assert refused.value.subject == "python"


def test_a_clone_with_no_origin_main_has_no_base(
    tmp_path: Path, leg: Enter, track: support.Track
) -> None:
    """No origin/main to have left: refused, in git's words."""
    root = tmp_path / "repo"
    history(root, track, {"pkg/sub.py": SUB})
    subprocess.run(
        ["git", "-C", str(root), "update-ref", "-d", "refs/remotes/origin/main"],
        check=True,
    )
    leg(root)
    with pytest.raises(findings.RefusedError) as refused:
        mutants_python.base()
    assert str(refused.value) == (
        "HEAD has no merge base with origin/main, so the change has no base to"
        " be measured from: fatal: Not a valid object name origin/main"
    )


def test_the_state_is_named_by_the_environment_then_the_base(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`state`: the pytest environment's key, then the base, for GITHUB_OUTPUT."""
    root = tmp_path / "repo"
    base, _ = history(root, track, {"pkg/sub.py": SUB})
    leg(root)
    assert mutants_python.main(["state"]) == 0
    key = pytest_env.key("audit:mutants: python")
    assert capfd.readouterr() == (f"environment={key}\nbase={base}\n", "")


def test_a_state_with_no_python_is_refused(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No `python3`: no key, said with its remedy, and nothing printed."""
    root = tmp_path / "repo"
    history(root, track, {"pkg/sub.py": SUB})
    leg(root)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(support.tool("git"))
    monkeypatch.setenv("PATH", str(bin_dir))
    assert launcher.ended(lambda: mutants_python.main(["state"])) == RED
    assert capfd.readouterr() == (
        "",
        (
            "audit:mutants: python: python3 missing — the pytest environment is"
            " built on the belt's python pin; run: mise install\n"
        ),
    )


def test_a_state_with_no_base_is_refused(
    tmp_path: Path,
    leg: Enter,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A push whose event names no base: the leg's finding, and nothing printed."""
    root = tmp_path / "repo"
    history(root, track, {"pkg/sub.py": SUB})
    leg(root)
    evented(monkeypatch, tmp_path, "push", {})
    assert launcher.ended(lambda: mutants_python.main(["state"])) == RED
    path = tmp_path / "event.json"
    assert capfd.readouterr() == (
        "",
        (
            f"audit:mutants: python: the event in {path} has no before, so the"
            " push's base is unknown\n"
        ),
    )
