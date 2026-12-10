"""The belt's mypy and ruff configs on a test file as its libraries write it (#2706).

The real mypy, under the delivered `mise/mypy.ini`, on a planted tree:
a test file that takes `pytest.fixture`, Hypothesis's `given` and
`functools.cache` from their own libraries is clean, and a package
module beside it holding a loose `json.loads` is still refused, the
test package's override reaching no belt code. The real ruff, under
the delivered `mise/ruff.toml`: a test file asserting `== 4` is clean,
and one with an autouse fixture is refused by that rule's name. The
belt's own `lint:python-types` rows are tests/test_python_types.py's.
"""

import subprocess
from typing import TYPE_CHECKING

from belt import pytest_env
from tests import support
from tests.repo import support as repo

if TYPE_CHECKING:
    from pathlib import Path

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


def planted(root: Path) -> Path:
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
    root = planted(tmp_path / "tree")
    venv = pytest_env.python("lint:python-types")
    done = subprocess.run(
        [
            "mypy",
            "--config-file",
            str(repo.MISE / "mypy.ini"),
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
        ["ruff", "check", "--config", str(repo.MISE / "ruff.toml"), str(test)],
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
            str(repo.MISE / "ruff.toml"),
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
