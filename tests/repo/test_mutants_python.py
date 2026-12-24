"""The Python mutation leg on the real mutmut, the belt's pin (#2177, #2706).

Each row plants a repository (a package, its tests and mutmut's own
`[mutmut]` section) and runs the leg in process, and mutmut, the tool,
on it, asserting the leg's exact words: a survivor red by its module
and function, a mutant no test reaches red by name, a timeout green
and counted killed, a run red at its baseline, a package with no
mutant, the gate's judgement of a touched module alone and of one with
no mutant (#2698), and the canon's shape, a mutated package named
`belt`. mutmut is given what it is designed
for (#2706): its section names the unit suite, so a repository row
that fails in any copy is copied and never run, and its two xdist
keys stop on pytest's warning about mutmut's own plugin unless the one
filter names it. The leg's own decisions are tests/unit/test_mutants_python.py's.
"""

import configparser
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher, mutants_python
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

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
WEAK = '''"""A module its test never checks."""


def weak(a: int) -> bool:
    """Called, and its answer never checked."""
    return a > 0
'''
# The canon's shape: the package mutated is `belt` itself, so the tree
# the belt sits in must not come before the copy.
BELT_TESTS = """from belt import add


def test_add() -> None:
    assert add.add(2, 3) == 5
"""
BELT_SETUP = support.MUTMUT_SETUP.replace("pkg/", "belt/")


@pytest.fixture
def leg(
    as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> Callable[[Path], None]:
    """Name the task audit:mutants, to step into a planted repository.

    Returns:
        The stepper.

    """
    as_task("audit:mutants")
    return monkeypatch.chdir


@pytest.fixture
def gate(
    as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> Callable[[Path], None]:
    """Name the gate's task, to step into a tree with its change's base.

    Returns:
        A function that commits what the tree tracks as origin/main's
        tip and steps in.

    """
    as_task("test:python-mutants")

    def enter(root: Path) -> None:
        support.commit_on_main(root)
        monkeypatch.chdir(root)

    return enter


def test_a_survivor_is_red_by_module_and_function_and_no_tests_by_name(
    tmp_path: Path,
    leg: Callable[[Path], None],
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The real mutmut: `weak`'s survivors and `untested`'s mutants, named."""
    leg(
        support.package_tree(
            tmp_path, "calc", support.CALC, support.CALC_TESTS, track=track
        )
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 1
    assert (
        "audit:mutants: pkg.calc.weak: 2 mutant(s) survived\n"
        "  pkg.calc.x_weak__mutmut_1\n"
        "  pkg.calc.x_weak__mutmut_2\n"
        "# pkg.calc.x_weak__mutmut_1: survived\n"
        "--- pkg/calc.py\n"
        "+++ pkg/calc.py\n"
        "@@ -1,3 +1,3 @@\n"
        " def weak(a: int) -> bool:\n"
        '     """Called, and its answer never checked."""\n'
        "-    return a > 0\n"
        "+    return a >= 0\n"
        "# pkg.calc.x_weak__mutmut_2: survived\n"
        "--- pkg/calc.py\n"
        "+++ pkg/calc.py\n"
        "@@ -1,3 +1,3 @@\n"
        " def weak(a: int) -> bool:\n"
        '     """Called, and its answer never checked."""\n'
        "-    return a > 0\n"
        "+    return a > 1\n"
        "audit:mutants: 2 mutant(s) no tests: no test reaches them in process\n"
        "  pkg.calc.x_untested__mutmut_1\n"
        "  pkg.calc.x_untested__mutmut_2\n"
    ) in err
    assert out.endswith("audit:mutants: python: 5 mutant(s), 1 killed\n")


def test_a_timeout_is_green_and_counted_killed(
    tmp_path: Path,
    leg: Callable[[Path], None],
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`i += 1` made `i -= 1` or `i = 1` never ends: the suite noticed, killed."""
    leg(support.package_tree(tmp_path / "repo", "spin", SPIN, SPIN_TESTS, track=track))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith("audit:mutants: python: 6 mutant(s), 6 killed\n")


BASELINE_RED = (
    support.CHAIN_TESTS
    + """

def test_red_at_the_baseline() -> None:
    assert chain.total(2, 3) == 6
"""
)


@pytest.mark.parametrize(
    "row",
    [
        ("pkg/chain.py", "1 mutant(s), 1 killed"),
        ("pkg/__init__.py", "none of the 3 mutant(s) is in pkg"),
    ],
    ids=["a function", "a docstring"],
)
def test_the_gate_judges_the_touched_module_alone(
    row: tuple[str, str],
    tmp_path: Path,
    gate: Callable[[Path], None],
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`pkg.weak`'s survivors are nobody's here, and `pkg` holds no mutant.

    For `pkg.x*` mutmut generates every mutant and runs its stats, then
    asserts "Filtered for specific mutants, but nothing matches" and
    exits 1; its list still names the others'.
    """
    path, said = row
    tests = support.CHAIN_TESTS.replace("import chain", "import chain, weak")
    tests += "\n\ndef test_weak() -> None:\n    weak.weak(5)\n"
    root = support.chain_tree(tmp_path / "repo", tests, track)
    (root / "pkg" / "weak.py").write_text(WEAK)
    track(root)
    gate(root)
    with (root / path).open("a") as file:
        file.write("# touched\n")
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith(f"test:python-mutants: python: {said}\n")


def test_a_failed_run_with_mutants_listed_is_red(
    tmp_path: Path,
    leg: Callable[[Path], None],
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A test fails at the baseline: the run's exit."""
    leg(support.chain_tree(tmp_path / "repo", BASELINE_RED, track))
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == 1
    assert err.endswith("audit:mutants: python: mutmut run exited 1; see above\n")


def test_a_package_with_no_mutant_is_red(
    tmp_path: Path,
    leg: Callable[[Path], None],
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every module function-free: mutmut lists nothing, so nothing holds one."""
    tests = "import pkg\n\n\ndef test_imports() -> None:\n    assert pkg\n"
    leg(
        support.package_tree(
            tmp_path, "__main__", "import sys\n\nsys.exit(0)\n", tests, track=track
        )
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == 1
    assert err.endswith("audit:mutants: python: mutmut run exited 1; see above\n")


def test_a_mutated_package_named_belt_is_imported_from_the_copy(
    tmp_path: Path,
    leg: Callable[[Path], None],
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon's shape: nothing of the belt's tree is on mutmut's path.

    `belt` is the copy's: were the belt's own tree ahead of it, `belt`
    would have no `add`, the baseline would fail and nothing would be
    killed.
    """
    planted = support.package_tree(
        tmp_path / "repo",
        "add",
        support.ADD,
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


# A unit row, and a repository row that reads the tree as files: in
# mutmut's copy it reads the rewrite and fails (#2706).
UNIT_ROW = """from pkg import add


def test_add() -> None:
    assert add.add(2, 3) == 5
"""
REPOSITORY_ROW = """from pathlib import Path


def test_the_source_is_as_written() -> None:
    root = Path(__file__).resolve().parent.parent.parent
    assert "mutmut" not in (root / "pkg" / "add.py").read_text()
"""
# What the planted section takes from the canon's own: the suite mutmut
# is handed, and its two whole-selection passes under xdist.
CANON_KEYS = (
    "pytest_add_cli_args_test_selection",
    "pytest_add_cli_args_stats_run",
    "pytest_add_cli_args_clean_run",
)


def canon_section(*, filtered: bool) -> str:
    """Write the canon's own `[mutmut]` keys for a planted `pkg/`.

    Unfiltered, each pass loses its `-W` and the filter after it.

    Returns:
        The planted setup.cfg's text.

    """
    parser = configparser.ConfigParser()
    parser.read_string((repo_support.CANON / "setup.cfg").read_text())
    lines = ["[mutmut]", "source_paths = pkg/"]
    for key in CANON_KEYS:
        words = [w for w in parser.get("mutmut", key).split("\n") if w]
        if not filtered and "-W" in words:
            at = words.index("-W")
            del words[at : at + 2]
        lines.append(f"{key} =")
        lines.extend(f"    {w}" for w in words)
    return "\n".join(lines) + "\n"


def suites(root: Path, setup: str, track: support.Track) -> Path:
    """Plant a package with a unit suite and a repository suite.

    Returns:
        The repository's root.

    """
    support.package_tree(root, "add", support.ADD, UNIT_ROW, track=track, setup=setup)
    for side, text in (("unit", UNIT_ROW), ("repo", REPOSITORY_ROW)):
        (root / "tests" / side).mkdir()
        (root / "tests" / side / "__init__.py").write_text("")
        (root / "tests" / side / "test_add.py").write_text(text)
    (root / "tests" / "test_add.py").unlink()
    (root / "tests" / "__init__.py").write_text("")
    track(root)
    return root


def test_the_canon_s_section_judges_only_the_unit_suite(
    tmp_path: Path,
    leg: Callable[[Path], None],
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Its passes under xdist, filtered: the unit row kills, the other is not run."""
    leg(suites(tmp_path / "repo", canon_section(filtered=True), track))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith("audit:mutants: python: 1 mutant(s), 1 killed\n")


def test_the_xdist_passes_with_no_filter_are_stopped_by_the_warning(
    tmp_path: Path,
    leg: Callable[[Path], None],
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The plugin mutmut loads after importing it warns: every warning an error."""
    leg(suites(tmp_path / "repo", canon_section(filtered=False), track))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 1
    assert "PytestAssertRewriteWarning: Module already imported" in out + err
    assert err.endswith("audit:mutants: python: mutmut run exited 1; see above\n")


# Unit rows that read the canon's identity declaration (security/),
# through belt/identity.py, measured red in mutmut's copy (#2706).
IDENTITY_ROWS = (
    "tests/unit/test_audit_scheduled.py::test_a_red_belt_half_stays_red",
    (
        "tests/unit/test_zizmor_signer.py"
        "::test_two_of_one_audit_in_one_file_are_two_messages"
    ),
)


def test_the_unit_rows_reading_the_identity_pass_in_mutmuts_copy(
    tmp_path: Path,
) -> None:
    """The canon's `also_copy` holds the tree its unit rows read (#2706).

    mutmut copies the package, the tests and setup.cfg, then each path
    `also_copy` names; a unit row that reads another tracked path fails
    its clean run there. The copy is planted from the canon's own
    tracked files and section, and the rows that read the identity run
    in it.
    """
    section = configparser.ConfigParser()
    section.read(repo_support.CANON / "setup.cfg")
    copied = section["mutmut"]["also_copy"].split()
    for name in repo_support.tracked(
        repo_support.CANON, "belt", "tests", "setup.cfg", *copied
    ):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((repo_support.CANON / name).read_bytes())
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            *("-c", str(tmp_path / "mise" / "pytest.toml")),
            *("--rootdir", str(tmp_path)),
            *("-p", "no:cacheprovider", "-n", "0", "-q"),
            *IDENTITY_ROWS,
        ],
        cwd=tmp_path,
        env=support.environment(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-2000:]
