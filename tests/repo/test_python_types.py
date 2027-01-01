"""The delivered mypy.ini, held by the real mypy (#1604, #2706).

Each `typed` row runs `belt python-types` in this process from a
planted tree, with the belt's pinned mypy, for what the delivered
`mise/mypy.ini` makes mypy refuse; with that mypy missing, or another
one on PATH, each is red by name (#3633).

The last rows run the real mypy and ruff, under the delivered
`mise/mypy.ini` and `mise/ruff.toml`, on a test file as its libraries
write it: one that takes `pytest.fixture`, Hypothesis's `given` and
`functools.cache` from their own libraries is clean, and a package
module beside it holding a loose `json.loads` is still refused, the
test package's override reaching no belt code; a test file asserting
`== 4` is clean, and one with an autouse fixture is refused by that
rule's name. The command's own rows, with a stand-in mypy, the seams
and the roots are tests/unit/test_python_types.py's.
"""

import os
import subprocess
import sys
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import pytest_env, python_types
from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support.python_types import IGNORED, TASK, Run, run

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins


@pytest.fixture(scope="session")
def _real_mypy() -> None:
    """Hold the mypy on PATH to the belt's pin, once per session.

    The command's own guard, so another mypy, or none, is red by name
    before a row reads what it printed.
    """
    python_types.pinned_mypy(repo_support.MISE)


class Typed(Protocol):
    """The `typed` fixture: run the command over planted files."""

    def __call__(self, files: dict[str, str]) -> Run:
        """Plant the files and run the command."""
        ...


@pytest.fixture
def typed(
    _real_mypy: None,
    as_task: Callable[[str], None],
    track: support.Track,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Typed:
    """Give a row the command, run in process from a planted tree.

    The pytest environment is the suite's own interpreter, which runs
    in it.

    Returns:
        The runner: `typed(files)`.

    """
    as_task(TASK)

    def python() -> str:
        return sys.executable

    monkeypatch.setattr(pytest_env, "python", python)

    def call(files: dict[str, str]) -> Run:
        return run(
            tmp_path / "repo", files, track=track, monkeypatch=monkeypatch, capfd=capfd
        )

    return call


# A row that asks for the fixture, in a session of its own.
ASKS = """\
import pytest

from tests.repo.test_python_types import _real_mypy


@pytest.mark.usefixtures("_real_mypy")
def test_asks() -> None:
    pass
"""


def test_a_mypy_that_is_not_the_pin_is_red(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
    track: support.Track,
) -> None:
    """Another version on PATH fails the row, naming it and the pin (#3633)."""
    other = store.plant(pytester.path / "bin" / "mypy", "#!/bin/sh\necho mypy 0.1.0\n")
    monkeypatch.setenv("PATH", str(other.parent), prepend=os.pathsep)
    pytester.makepyfile(ASKS)
    track(pytester.path)
    result = pytester.runpytest_inprocess()
    result.assert_outcomes(errors=1)
    pin = python_types.pinned(repo_support.MISE)
    result.stdout.fnmatch_lines([f"*mypy 0.1.0 is running but the belt pins '{pin}'"])


CLEAN = {"a.py": "X: int = 1\n"}


# What the delivered config makes the pinned mypy refuse.
def test_the_delivered_config_missing_is_mypys_refusal(
    typed: Typed,
    belt: repo_support.Belt,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No mypy.ini in the belt: mypy names the file and exits 2, no finding."""
    planted = belt(tmp_path / "belt")
    (planted / "mypy.ini").unlink()
    monkeypatch.setattr(python_types, "MISE", planted)
    done = typed(CLEAN)
    assert done.status == 2
    assert f"mypy: error: Cannot find config file '{planted}/mypy.ini'" in done.out
    assert f"{TASK}: mypy exited 2: it could not judge every file" in done.err


def test_the_config_a_finding_is_red(typed: Typed) -> None:
    """An unvalidated json value is refused where it is read."""
    text = "import json\n\n\ndef f(s: str) -> int:\n    return len(json.loads(s))\n"
    done = typed({"a.py": text})
    assert done.status == 1
    assert 'a.py:5: error: Expression has type "Any"  [misc]' in done.out


def test_an_untyped_fixture_builder_is_red(typed: Typed) -> None:
    """A test's data builder with no signature reds the gate (#1604).

    The shape #1604 ran down: a function that builds test data with
    no signature. It fails before the rename, with no such task.
    """
    text = "def build(name):\n    return {'name': name}\n"
    done = typed({"test_a.py": text})
    assert done.status == 1
    assert (
        "test_a.py:1: error: Function is missing a type annotation  [no-untyped-def]"
    ) in done.out
    assert f"{TASK}: mypy exited 1" in done.err


def test_an_unused_suppression_is_red(typed: Typed) -> None:
    """A coded ignore that suppresses nothing is mypy's unused-ignore."""
    done = typed({"a.py": "X: int = 1  # type: ignore[misc]\n"})
    assert done.status == 1
    assert 'a.py:1: error: Unused "type: ignore" comment  [unused-ignore]' in done.out


def test_a_used_coded_suppression_is_red(typed: Typed) -> None:
    """No escape is left: mypy is satisfied, and the seam guard reds it."""
    done = typed({"a.py": 'X: int = "s"  # type: ignore[assignment]\n'})
    assert done.status == 1
    assert "a.py:1: error" not in done.out
    assert f"  a.py:1: {IGNORED}\n" in done.err


def test_a_neighbour_and_a_sibling_root_are_imported_typed(typed: Typed) -> None:
    """Both imports are read from the derived roots (#1634).

    `test_x.py` imports a helper beside it, and one in a sibling root
    named from its own `__file__`; each is typed, so a wrong use of
    either is a finding, not an untyped `Any`.
    """
    files = {
        "lib/helper.py": "NAME: str = 'x'\n",
        "tools/shared.py": "COUNT: int = 1\n",
        "lib/test_x.py": (
            "import sys\n"
            "from pathlib import Path\n\n"
            "import helper\n\n"
            "sys.path.append(str(support.CANON"
            ' / "tools"))\n\n'
            "import shared\n\n"
            "A: int = helper.NAME\n"
            "B: str = shared.COUNT\n"
        ),
    }
    done = typed(files)
    assert done.status == 1
    assert "import-not-found" not in done.out
    wrong = "error: Incompatible types in assignment (expression has type"
    assert f'lib/test_x.py:10: {wrong} "str", variable has type "int")' in done.out
    assert f'lib/test_x.py:11: {wrong} "int", variable has type "str")' in done.out


def test_a_repository_config_does_not_outrank_the_belt(typed: Typed) -> None:
    """mypy.ini and pyproject.toml saying ignore_errors change nothing."""
    files = {
        "a.py": 'X: int = "s"\n',
        "mypy.ini": "[mypy]\nignore_errors = True\n",
        "pyproject.toml": "[tool.mypy]\nignore_errors = true\n",
    }
    done = typed(files)
    assert done.status == 1
    assert "a.py:1: error: Incompatible types in assignment" in done.out


PROPERTY = """\
\"\"\"A property.\"\"\"

from hypothesis import given
from hypothesis import strategies as st


class Holds:
    \"\"\"Doubling.\"\"\"

    @given(st.integers(), st.data())
    def test_double(self, n: int, data: st.DataObject) -> None:
        \"\"\"Even.\"\"\"
        assert (2 * n + 2 * data.draw(st.integers())) % 2 == 0
"""


# A test file as pytest and Hypothesis document it, in the test
# package, under the delivered config and its `[mypy-tests.*]` (#2706).
TESTS = {"tests/__init__.py": '"""The tests."""\n'}


def test_a_property_is_clean(typed: Typed) -> None:
    """Hypothesis's `given` on a method: no finding on it or the test (#2706)."""
    done = typed({**TESTS, "tests/prop_a.py": PROPERTY})
    assert done.status == 0, done.out + done.err
    assert f"{TASK}: 2 file(s) clean under mypy" in done.out


def test_the_body_is_still_checked(typed: Typed) -> None:
    """An `int` parameter used as a `str` is red."""
    text = PROPERTY.replace("% 2 == 0\n", "% 2 == 0\n        n.upper()\n")
    assert text != PROPERTY
    done = typed({**TESTS, "tests/prop_a.py": text})
    assert done.status == 1
    assert 'error: "int" has no attribute "upper"  [attr-defined]' in done.out


PYTEST_IMPORT = "import pytest\n"
NOT_FOUND = (
    'error: Cannot find implementation or library stub for module named "pytest"'
    "  [import-not-found]"
)


def test_a_command_that_imports_pytest_is_red(typed: Typed) -> None:
    """A module no test path names runs on `python3`, where pytest is not (#2229).

    It fails before the split, where every file was read on the venv.
    """
    done = typed({"tool.py": PYTEST_IMPORT})
    assert done.status == 1
    assert f"tool.py:1: {NOT_FOUND}" in done.out
    assert f"{TASK}: mypy exited 1" in done.err


@pytest.mark.parametrize(
    "name",
    [
        "test_a.py",
        "suite/conftest.py",
        "suite/deeper/helper.py",
        "pkg/testing/tool.py",
    ],
    ids=["a test", "a conftest", "beside a conftest", "a testing package"],
)
def test_a_tests_own_file_imports_pytest_clean(name: str, typed: Typed) -> None:
    """Each venv path form imports pytest clean, on the venv's interpreter."""
    files = {
        name: PYTEST_IMPORT,
        "suite/conftest.py": PYTEST_IMPORT,
        "pkg/testing/__init__.py": "",
    }
    done = typed(files)
    assert done.status == 0, done.out + done.err
    assert NOT_FOUND not in done.out


MODULE_PROPERTY = """\
\"\"\"A property on a module function.\"\"\"

from hypothesis import given
from hypothesis import strategies as st


@given(st.integers(), st.text())
def test_pair(n: int, s: str) -> None:
    \"\"\"Both kept.\"\"\"
    assert (n, s) == (n, s)
"""


def test_given_on_a_module_function_is_clean(typed: Typed) -> None:
    """Hypothesis's `given` on a module function, no `self`, is clean (#2706)."""
    done = typed({**TESTS, "tests/prop_a.py": MODULE_PROPERTY})
    assert done.status == 0, done.out + done.err
    assert f"{TASK}: 2 file(s) clean under mypy" in done.out


FIXTURES = """\
\"\"\"Fixtures.\"\"\"

from collections.abc import Iterator

import pytest


@pytest.fixture
def word() -> str:
    \"\"\"A word.\"\"\"
    return "a"


@pytest.fixture(params=["a", "b"])
def letter(request: pytest.FixtureRequest, word: str) -> str:
    \"\"\"Each letter in turn, after a word.\"\"\"
    return str(request.param) + word


@pytest.fixture
def words() -> Iterator[list[str]]:
    \"\"\"Words, torn down after.\"\"\"
    yield ["a"]


class TestShared:
    \"\"\"A class's rows.\"\"\"

    @pytest.fixture(scope="class")
    def shared(self) -> int:
        \"\"\"Shared by the class.\"\"\"
        return 1

    def test_word(self, word: str) -> None:
        \"\"\"Holds.\"\"\"
        assert word
"""


def test_pytest_s_fixture_is_clean(typed: Typed) -> None:
    """pytest.fixture bare, generator, class-scoped and parametrized: no finding."""
    done = typed({**TESTS, "tests/test_a.py": FIXTURES})
    assert done.status == 0, done.out + done.err
    assert f"{TASK}: 2 file(s) clean under mypy" in done.out


DOCUMENTED = '''"""A test file written as pytest, Hypothesis and functools document."""

import functools

import pytest
from hypothesis import given
from hypothesis import strategies as st


@functools.cache
def four() -> int:
    """Four, once."""
    return 4


@pytest.fixture
def two() -> int:
    """Two."""
    return 2


def test_two_and_two(two: int) -> None:
    """Four."""
    assert two + two == four()


@given(st.integers())
def test_zero_adds_nothing(n: int) -> None:
    """Zero is the sum's identity."""
    assert n + 0 == n
'''
LOOSE = '''"""A package module that reads a document loosely."""

import json


def count(text: str) -> int:
    """Read the count."""
    return int(json.loads(text)["n"])
'''
AUTOUSE = '''"""A test file whose fixture no test asked for."""

import pytest


@pytest.fixture(autouse=True)
def quiet() -> None:
    """Hold every test."""


def test_four() -> None:
    """Four."""
    assert 2 + 2 == 4
'''


def documented_tree(root: Path) -> Path:
    """Plant a package and a test package, each with one module.

    Returns:
        The tree's root.

    """
    for package, name, text in (
        ("tests", "test_doc.py", DOCUMENTED),
        ("pkg", "m.py", LOOSE),
    ):
        (root / package).mkdir(parents=True)
        (root / package / "__init__.py").write_text(f'"""The {package} package."""\n')
        (root / package / name).write_text(text)
    return root


def test_mypy_holds_the_package_and_frees_the_test_file(tmp_path: Path) -> None:
    """The documented test file clean; the loose read refused, `Any` by name."""
    root = documented_tree(tmp_path / "tree")
    venv = pytest_env.python()
    done = subprocess.run(
        [
            "mypy",
            "--config-file",
            str(repo_support.MISE / "mypy.ini"),
            "--python-executable",
            venv,
            "tests/test_doc.py",
            "pkg/m.py",
        ],
        cwd=root,
        env=support.environment(),
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stdout) == (
        1,
        (
            'pkg/m.py:8: error: Expression has type "Any"  [misc]\n'
            "Found 1 error in 1 file (checked 2 source files)\n"
        ),
    )


def test_ruff_frees_a_literal_in_an_assertion(tmp_path: Path) -> None:
    """`== 4` against the literal it expects: clean in a test file."""
    (tmp_path / "__init__.py").write_text('"""A test package."""\n')
    test = tmp_path / "test_doc.py"
    test.write_text(DOCUMENTED)
    done = subprocess.run(
        ["ruff", "check", "--config", str(repo_support.MISE / "ruff.toml"), str(test)],
        env=support.environment(),
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stdout) == (0, "All checks passed!\n")


def test_ruff_refuses_an_autouse_fixture(tmp_path: Path) -> None:
    """What a test depends on is in its signature: the rule by its name."""
    (tmp_path / "__init__.py").write_text('"""A test package."""\n')
    test = tmp_path / "test_autouse.py"
    test.write_text(AUTOUSE)
    done = subprocess.run(
        [
            "ruff",
            "check",
            "--config",
            str(repo_support.MISE / "ruff.toml"),
            "--output-format",
            "concise",
            str(test),
        ],
        env=support.environment(),
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stdout) == (
        1,
        (
            f"{test}:6:17: pytest-fixture-autouse: Avoid using `autouse=True`"
            " in `pytest.fixture` decorators\nFound 1 error.\n"
        ),
    )
