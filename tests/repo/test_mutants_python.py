"""The Python mutation leg on the real mutmut, the belt's pin (#2177, #2706).

Each row plants a repository (a package, its tests and mutmut's own
`[mutmut]` section) and runs the leg in process, and mutmut, the tool,
on it, asserting the leg's exact words: a survivor red by its module
and function, a mutant no test reaches red by name, one whose tests
ended in an exception red with its code (#3198), a timeout green and
counted killed, a shard's share, a shard with no mutant, the
gate's listing and its judgement of a touched function alone (#2698,
#3089), by the mutants a shard is dealt and no other (#3829), and alike
from nothing and from the `mutants/` a push's `build` left (#3310), a run
red at its baseline, a package with no mutant, and the canon's shape,
a mutated package named `belt`. mutmut is given what it is designed
for (#2706): its section names the unit suite, so a repository row
that fails in any copy is copied and never run, and its two xdist
keys stop on pytest's warning about mutmut's own plugin unless the one
filter names it. The leg's own decisions are tests/unit/test_mutants_python.py's.
"""

import configparser
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import launcher, mutants_python, pytest_env
from tests.repo import support as repo_support
from tests.support import sessions
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

# How the leg names itself in its log, run as the weekly task.
LABEL = "audit:mutants: python"
# And run as the gate's.
GATED = "test:python-mutants: python"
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
# Beside the chain's function in one module: one its test never checks,
# and one under a caching decorator, where mutmut makes no mutant.
BESIDE = '''

def weak(a: int) -> bool:
    """Called, and its answer never checked."""
    return a > 0


@functools.cache
def held(a: int) -> int:
    """Double."""
    return a * 2
'''
# The canon's shape: the package mutated is `belt` itself, so the tree
# the belt sits in must not come before the copy.
BELT_TESTS = """from belt import add


def test_add() -> None:
    assert add.add(2, 3) == 5
"""
BELT_SETUP = support.MUTMUT_SETUP.replace("pkg/", "belt/")


@pytest.fixture
def _reachable(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let the leg's session reach systemd's user manager (#3211)."""
    for name, value in sessions.reachable().items():
        monkeypatch.setenv(name, value)


pytestmark = pytest.mark.usefixtures("_reachable")


def test_a_survivor_is_red_by_module_and_function_and_no_tests_by_name(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The real mutmut: `weak`'s survivors and `untested`'s mutants, named."""
    mutants_leg(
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
        "    tests ran: tests/test_calc.py::test_weak\n"
        "# pkg.calc.x_weak__mutmut_2: survived\n"
        "--- pkg/calc.py\n"
        "+++ pkg/calc.py\n"
        "@@ -1,3 +1,3 @@\n"
        " def weak(a: int) -> bool:\n"
        '     """Called, and its answer never checked."""\n'
        "-    return a > 0\n"
        "+    return a > 1\n"
        "    tests ran: tests/test_calc.py::test_weak\n"
        "audit:mutants: 2 mutant(s) no tests: no test reaches them in process\n"
        "  pkg.calc.x_untested__mutmut_1: exit 33\n"
        "  pkg.calc.x_untested__mutmut_2: exit 33\n"
    ) in err
    assert out.endswith(
        f"{LABEL}: 5 mutant(s), 1 killed (0 by the memory cap), shard 1/1\n"
    )


# An exception in this hook leaves pytest's own run, as the race in its
# cleanup does (#2810): it is raised under the one mutant of `add` alone.
LEAVES = '''"""A session that cannot end where the sum is wrong."""

from pkg import add


def pytest_sessionfinish() -> None:
    if add.add(2, 3) != 5:
        raise RuntimeError("left the test run")
'''


def test_a_mutant_whose_test_run_an_exception_left_is_red_with_its_code(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The real mutmut calls it `suspicious` and keeps 35 (#3198)."""
    root = support.package_tree(
        tmp_path / "repo", "add", support.ADD, UNIT_ROW, track=track
    )
    (root / "tests" / "conftest.py").write_text(LEAVES)
    track(root)
    mutants_leg(root)
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert (status, err) == (
        1,
        (
            "audit:mutants: 1 mutant(s) suspicious: an outcome that is not a kill\n"
            "  pkg.add.x_add__mutmut_1: exit 35\n"
        ),
    )
    assert out.endswith(
        f"{LABEL}: 1 mutant(s), 0 killed (0 by the memory cap), shard 1/1\n"
    )


def test_a_timeout_is_green_and_counted_killed(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`i += 1` made `i -= 1` or `i = 1` never ends: the suite noticed, killed."""
    mutants_leg(
        support.package_tree(tmp_path / "repo", "spin", SPIN, SPIN_TESTS, track=track),
        "1/1",
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith(
        f"{LABEL}: 6 mutant(s), 6 killed (0 by the memory cap), shard 1/1\n"
    )
    tsv = (tmp_path / "summary" / "python.tsv").read_text()
    assert tsv == "1/1\t6\t6\t0\t0\tshard\n"


@pytest.mark.parametrize(
    "row", [pytest.param(("1/2", 3), id="first"), pytest.param(("2/2", 1), id="last")]
)
def test_a_shard_runs_its_share_of_the_modules(
    row: tuple[str, int],
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Of pkg, pkg.add and pkg.sub, 1/2 takes the first and third, 2/2 the second.

    `pkg` has no function, so 1/2 judges pkg.sub's three mutants and 2/2
    pkg.add's one.
    """
    shard, mutants = row
    root = support.package_tree(
        tmp_path / "repo", "add", support.ADD, support.SHARED_TESTS, track=track
    )
    (root / "pkg" / "sub.py").write_text(support.SUB)
    track(root)
    mutants_leg(root, shard)
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    said = f"{mutants} mutant(s), {mutants} killed (0 by the memory cap), shard {shard}"
    assert out.endswith(f"audit:mutants: python: {said}\n")
    tsv = (tmp_path / "summary" / "python.tsv").read_text()
    assert tsv == f"{shard}\t{mutants}\t{mutants}\t0\t0\tshard\n"


# A pragma on the first line of a call, whose hidden mutant changes the
# next; one on a docstring's line; and two in one function, one stale.
PRAGMAS = '''"""Pragmas, some of which hide a mutant."""


def spread(text: str) -> list[str]:
    """Split."""
    return text.split(  # pragma: no mutate -- a call over lines
        ",",
    )


def told(a: int) -> int:
    """Double."""  # pragma: no mutate -- a docstring
    return a * 2


def both(a: int) -> int:
    """Add three."""  # pragma: no mutate -- a docstring too
    return a + 3  # pragma: no mutate -- the sum
'''
PRAGMAS_TESTS = """from pkg import pragmas


def test_each() -> None:
    assert pragmas.spread("a,b") == ["a", "b"]
    assert pragmas.told(3) == 6
    assert pragmas.both(2) == 5
"""


def test_a_pragma_that_hides_no_mutant_is_red_and_no_other_is(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The real mutmut is asked, a generation for each of `both`'s two (#3177)."""
    mutants_leg(
        support.package_tree(
            tmp_path / "repo", "pragmas", PRAGMAS, PRAGMAS_TESTS, track=track
        )
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    said = "removing this pragma alone adds no mutant"
    assert (status, err) == (
        1,
        (
            f"audit:mutants: pkg/pragmas.py:12: {said}\n"
            f"audit:mutants: pkg/pragmas.py:17: {said}\n"
        ),
    )
    assert "survived" not in out
    # The hidden mutant is the call's one argument, on the line below it.
    assert mutants_python.held("pkg/pragmas.py")[0].comment.line == 6


BASELINE_RED = (
    support.CHAIN_TESTS
    + """

def test_red_at_the_baseline() -> None:
    assert chain.total(2, 3) == 6
"""
)


def test_a_shard_whose_modules_hold_no_mutant_is_green_by_name(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """1/3 holds `pkg`, a docstring: mutmut's assertion, its list chain's.

    mutmut generates every mutant and runs its stats, then asserts
    "Filtered for specific mutants, but nothing matches" for `pkg.x*`
    and exits 1; its list still names pkg.chain's one mutant.
    """
    mutants_leg(
        support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track), "1/3"
    )
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith(
        "audit:mutants: python: shard 1/3 holds none of the 1 mutant(s)\n"
    )
    tsv = (tmp_path / "summary" / "python.tsv").read_text()
    assert tsv == "1/3\t0\t0\t0\t0\tshard\n"


@pytest.fixture
def beside(
    tmp_path: Path, mutants_gate: Callable[[Path], None], track: support.Track
) -> Callable[[str], None]:
    """Plant the chain with `weak` and `held` in its module, the change's base.

    Returns:
        A function that changes the docstring it is given.

    """
    tests = support.CHAIN_TESTS + "    chain.weak(5)\n    assert chain.held(2) == 4\n"
    root = support.chain_tree(tmp_path / "repo", tests, track)
    module = root / "pkg" / "chain.py"
    chain = support.CHAIN.replace("\n\n\n", "\n\nimport functools\n\n\n", 1)
    module.write_text(chain + BESIDE)
    track(root)
    mutants_gate(root)

    def change(docstring: str) -> None:
        text = module.read_text()
        assert docstring in text
        module.write_text(text.replace(docstring, '"""Changed."""'))

    return change


def test_the_gate_judges_the_touched_function_alone(
    beside: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """`weak`'s survivors, in the same file, are nobody's here (#3089)."""
    beside('"""Add."""')
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (
        f"{GATED}: shard 1/1 judges 1 of 1 mutant(s):\n  pkg.chain:total: 1\n"
    ) in out
    assert out.endswith(
        f"{GATED}: 1 mutant(s), 1 killed (0 by the memory cap), shard 1/1\n"
    )


def test_a_touched_function_that_holds_no_mutant_starts_no_run(
    beside: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """None is made under a caching decorator: mutmut's list names the others' alone."""
    beside('"""Double."""')
    status = launcher.ended(lambda: mutants_python.main(["gate"]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith(f"{GATED}: shard 1/1 holds none of the 0 mutant(s)\n")
    assert not Path("mutants").exists()


# Two functions, one of several mutants.
SEVERAL = '''"""Two functions."""


def scale(a: int, b: int) -> int:
    """Scale."""
    c = a * 2
    return c + b - 1


def add(a: int, b: int) -> int:
    """Add."""
    return a + b
'''
SEVERAL_TESTS = """from pkg import several


def test_scale() -> None:
    assert several.scale(3, 5) == 10


def test_add() -> None:
    assert several.add(2, 3) == 5
"""


@pytest.fixture
def several(
    tmp_path: Path, mutants_gate: Callable[[Path], None], track: support.Track
) -> list[str]:
    """Plant the two functions, a change to each, and list their mutants.

    Returns:
        Each mutant's name, sorted, as mutmut generates them.

    """
    root = support.package_tree(
        tmp_path / "repo", "several", SEVERAL, SEVERAL_TESTS, track=track
    )
    mutants_gate(root)
    module = root / "pkg" / "several.py"
    module.write_text(SEVERAL.replace('Scale."', 'Rescale."').replace('Add."', 'Sum."'))
    venv = pytest_env.python()
    return sorted(
        mutants_python.generated(venv, {"pkg/several.py": module.read_text()})
    )


def test_a_shard_s_run_judges_the_mutants_it_is_named_and_no_other(
    several: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the run, mutmut's own list leaves every other `not checked`.

    The other shard holds mutants of the same function as this one does.
    """
    monkeypatch.setenv("MUTANTS_SHARD", "2/2")
    assert mutants_python.main(["gate"]) == 0
    mine = several[1::2]
    assert {name.rpartition("__mutmut_")[0] for name in several[::2]} & {
        name.rpartition("__mutmut_")[0] for name in mine
    }
    after = mutants_python.listed(
        mutants_python.listing(pytest_env.python(), Path.cwd())
    )
    assert after == {
        name: "killed" if name in mine else "not checked" for name in several
    }


def test_the_listing_counts_what_the_real_mutmut_generates(
    several: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Fewer than 20: one runner, and no copy left in the checkout."""
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert mutants_python.main(["listing", "8"]) == 0
    assert capfd.readouterr().out.endswith(
        f"{GATED}: {len(several)} mutant(s) listed\n"
    )
    assert output.read_text() == f"count={len(several)}\nshards=[1]\nof=1\n"
    assert not Path("mutants").exists()


# A push's tree (#3310): a module the change is made to and one it leaves, a
# function nothing reaches, and a file the tests read that is no Python.
KEPT = {
    "pkg/__init__.py": '"""A package."""\n',
    "pkg/one.py": '''"""One."""


def double(a: int) -> int:
    """Double."""
    return a * 2


def old(a: int) -> int:
    """Add three."""
    return a + 3


def weak(a: int) -> bool:
    """Called, and its answer never checked."""
    return a > 0


def seed(a: int) -> int:
    """Nothing calls this yet."""
    return a + 7
''',
    "pkg/two.py": support.ADD,
    "tests/__init__.py": "",
    "tests/conftest.py": "import pytest\n\nfrom pkg import one\n",
    "tests/test_one.py": """from pkg import one


def test_double() -> None:
    assert one.double(3) == 6


def test_weak() -> None:
    one.weak(5)
""",
    "tests/test_old.py": """from pkg import one


def test_old() -> None:
    assert one.old(2) == 5
""",
    "tests/test_two.py": """from pathlib import Path

from pkg import one, two


def test_add() -> None:
    assert two.add(2, 3) == 5


def test_words() -> None:
    if Path("words.txt").read_text() == "two\\n":
        assert one.seed(1) == 8
""",
    "words.txt": "one\n",
}
DOUBLE = "    return a * 2\n"
# What the function's first mutant is on the kept map, and then on this tree's.
SEED_LINES = [f"{sign} pkg.one.x_seed__mutmut_1\n" for sign in ("🫥", "🎉")]
SEEDED = """

@pytest.fixture(autouse=True)
def _seeded() -> None:
    assert one.seed(1) == 8
"""


def edited(tree: Path) -> None:
    """Rewrite one function."""
    module = tree / "pkg" / "one.py"
    module.write_text(module.read_text().replace(DOUBLE, "    return a + a\n"))


def extracted(tree: Path) -> None:
    """Move a function's work into a helper no test names."""
    module = tree / "pkg" / "one.py"
    helper = f'\n\ndef twice(a: int) -> int:\n    """Double."""\n{DOUBLE}'
    text = module.read_text().replace(DOUBLE, "    return twice(a)\n")
    module.write_text(text + helper)


def replaced(tree: Path) -> None:
    """Delete a test file, and give its function another name and test."""
    module = tree / "pkg" / "one.py"
    module.write_text(module.read_text().replace("def old", "def fresh"))
    test = tree / "tests" / "test_old.py"
    text = test.read_text().replace("old", "fresh")
    test.unlink()
    (tree / "tests" / "test_fresh.py").write_text(text)


def touch_seed(tree: Path) -> None:
    """Touch the function nothing reached at the push."""
    module = tree / "pkg" / "one.py"
    module.write_text(module.read_text().replace("calls this yet", "else calls this"))


def seeded(tree: Path) -> None:
    """Have the conftest alone reach the function the change touches."""
    touch_seed(tree)
    conftest = tree / "tests" / "conftest.py"
    conftest.write_text(conftest.read_text() + SEEDED)


def worded(tree: Path) -> None:
    """Have the file a test reads alone make it reach the function."""
    touch_seed(tree)
    (tree / "words.txt").write_text("two\n")


def unchecked(tree: Path) -> None:
    """Touch the function whose answer no test checks."""
    module = tree / "pkg" / "one.py"
    module.write_text(module.read_text().replace("Called, and", "It is called, and"))


@pytest.fixture
def pushed(
    tmp_path: Path, mutants_gate: Callable[[Path], None], track: support.Track
) -> Path:
    """Plant the push's tree and fill its `mutants/`, as the push's job does.

    Returns:
        The tree.

    """
    root = tmp_path / "push"
    setup = f"{support.MUTMUT_SETUP}also_copy = words.txt\n"
    for name, text in {**KEPT, "setup.cfg": setup}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    track(root)
    mutants_gate(root)
    assert mutants_python.main(["build"]) == 0
    return root


type Verdict = tuple[int, list[str], str]


@pytest.fixture
def judged(
    pushed: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Callable[[Callable[[Path], None], str], tuple[Verdict, str]]:
    """Judge a change to the push's tree as a runner of the gate does.

    Returns:
        A function that makes the change in a tree checked out afresh, given
        the push's `mutants/`, file times and all, where the tree is `kept`.
        It returns the status, how many mutants the leg judged and what it
        made of them, and its findings; and all that was printed.

    """

    def judge(change: Callable[[Path], None], name: str) -> tuple[Verdict, str]:
        tree = pushed.parent / name
        for args in (
            ("clone", "-q", str(pushed), str(tree)),
            ("-C", str(tree), "update-ref", "refs/remotes/origin/main", "HEAD"),
        ):
            subprocess.run(["git", *args], env=support.environment(), check=True)
        change(tree)
        track(tree)
        if name == "kept":
            shutil.copytree(pushed / "mutants", tree / "mutants")
        monkeypatch.chdir(tree)
        capfd.readouterr()
        status = launcher.ended(lambda: mutants_python.main(["gate"]))
        out, err = capfd.readouterr()
        # Past the line that names the base, less one on a second run.
        lines = [line for line in out.splitlines() if line.startswith(GATED)]
        return (status, [lines[1], lines[-1]], err), out

    return judge


@pytest.mark.parametrize(
    ("change", "want", "lines"),
    [
        (edited, (0, 1, 1), ["Found 1 new or changed tests, "]),
        (extracted, (0, 3, 1), ["Found 1 new or changed tests, "]),
        (replaced, (0, 2, 1), ["1 test file(s) changed since the last run"]),
        (seeded, (0, 2, 2), SEED_LINES),
        (worded, (0, 2, 2), SEED_LINES),
        (unchecked, (1, 2, 2), ["🙁 pkg.one.x_weak__mutmut_1\n"] * 2),
    ],
    ids=["edited", "extracted", "replaced", "seeded", "worded", "unchecked"],
)
def test_a_run_from_the_kept_mutants_gives_the_verdict_of_one_from_nothing(
    change: Callable[[Path], None],
    want: tuple[int, int, int],
    lines: list[str],
    judged: Callable[[Callable[[Path], None], str], tuple[Verdict, str]],
) -> None:
    """The status, the counts and the findings, each alike.

    mutmut's own lines say what it made again: one module, and of the suite
    the tests that reach the edited functions alone. A mutant the kept map
    does not kill has a second run, and no other does.
    """
    nothing, _ = judged(change, "nothing")
    kept, out = judged(change, "kept")
    assert kept == nothing
    status, mutants, runs = want
    assert kept[0] == status
    assert kept[1][0] == (
        f"{GATED}: shard 1/1 judges {mutants} of {mutants} mutant(s):"
    )
    assert "(1 files mutated, 0 ignored, 2 unmodified)" in out
    assert out.count("Running mutation testing\n") == runs
    at = -1
    for line in lines:
        at = out.index(line, at + 1)


def test_a_failed_run_with_the_shards_mutants_listed_is_red(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """3/3 holds pkg.chain, and a test fails at the baseline: the run's exit."""
    mutants_leg(support.chain_tree(tmp_path / "repo", BASELINE_RED, track), "3/3")
    status = launcher.ended(lambda: mutants_python.main([]))
    err = capfd.readouterr().err
    assert status == 1
    assert err.endswith("audit:mutants: python: mutmut run exited 1; see above\n")
    assert not (tmp_path / "summary" / "python.tsv").exists()


def test_a_package_with_no_mutant_is_red(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every module function-free: mutmut lists nothing, so nothing holds one."""
    tests = "import pkg\n\n\ndef test_imports() -> None:\n    assert pkg\n"
    mutants_leg(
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
    mutants_leg: support.Enter,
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
    mutants_leg(planted)
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith(
        f"{LABEL}: 1 mutant(s), 1 killed (0 by the memory cap), shard 1/1\n"
    )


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
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Its passes under xdist, filtered: the unit row kills, the other is not run."""
    mutants_leg(suites(tmp_path / "repo", canon_section(filtered=True), track))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.endswith(
        f"{LABEL}: 1 mutant(s), 1 killed (0 by the memory cap), shard 1/1\n"
    )


def test_the_xdist_passes_with_no_filter_are_stopped_by_the_warning(
    tmp_path: Path,
    mutants_leg: support.Enter,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The plugin mutmut loads after importing it warns: every warning an error."""
    mutants_leg(suites(tmp_path / "repo", canon_section(filtered=False), track))
    status = launcher.ended(lambda: mutants_python.main([]))
    out, err = capfd.readouterr()
    assert status == 1
    assert "PytestAssertRewriteWarning: Module already imported" in out + err
    assert err.endswith("audit:mutants: python: mutmut run exited 1; see above\n")


# A unit row that reads the canon's identity declaration (security/),
# through belt/identity.py, measured red in mutmut's copy (#2706).
IDENTITY_ROW = "tests/unit/test_audit_scheduled.py::test_a_red_belt_half_stays_red"


def test_the_unit_row_reading_the_identity_passes_in_mutmuts_copy(
    tmp_path: Path,
) -> None:
    """The canon's `also_copy` holds the tree its unit rows read (#2706).

    mutmut copies the package, the tests and setup.cfg, then each path
    `also_copy` names; a unit row that reads another tracked path fails
    its clean run there. The copy is planted from the canon's own
    tracked files and section, and the row that reads the identity runs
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
            IDENTITY_ROW,
        ],
        cwd=tmp_path,
        env=support.environment(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-2000:]
