"""Planted rows for the delivered ruff config's subprocess rules (#1838).

Two more rows pin the mutation pragma's width (#2428): a trailing
`# pragma: no mutate -- <reason>` is left out of E501's count, and
code before it is not.

Two pin PLC1901's scope (#2602): a test asserts the exact outcome, so
`assert out == ""` is clean in a test file, where `not out` would pass
on `None`, and the same line is red in any other file.

Five pin #2746: a raise carries its words with no `msg` first, a
one-line docstring owes no sections and a longer one still owes
`Returns:` and `Raises:`, and a preview rule is on when it is named.

The config turns off S404, S603 and S606: all three are bandit's audit
prompts, and none can be passed by code that hands a process an argument
it was given, or that becomes another program with `os.exec*` (#2313),
so each was a suppression comment at every site, or a design bent around
the rule. S607 is off too: a tool is started by its bare name, found on
the child's PATH, and no full path to it can be written (#2460). What
stays on is what code CAN pass: `shell=True` (S602).

Each row runs the pinned ruff on a planted file with the DELIVERED
config, and a red row asserts the rule's NAME in the output, not only
the exit status: a file can be red for a reason that is not the row's,
and then the row would pass for the wrong one.
"""

import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from belt.tree import MISE

if TYPE_CHECKING:
    from tests.support import shared as support

CONFIG = MISE / "ruff.toml"

# A helper the config must leave alone: it imports subprocess and
# passes a module constant and an argument it was given, the shape
# S404 and S603 flagged at every site and no code can avoid.
CLEAN = '''"""A planted helper."""

import subprocess

TOOL = "/usr/bin/git"


def run(path: str) -> None:
    """Run the tool on a path it was given."""
    subprocess.run([TOOL, str(path)], check=True)
'''

SHELL = '''"""A planted helper."""

import subprocess


def run(cmd: str) -> None:
    """Run a command line through a shell."""
    subprocess.run(cmd, shell=True, check=True)
'''

EXEC = '''"""A planted helper."""

import os


def become(path: str) -> None:
    """Become the program at a path it was given."""
    os.execve("/bin/sh", ["sh", "-c", path], os.environ)
'''

PARTIAL = '''"""A planted helper."""

import subprocess


def run() -> None:
    """Run a tool found by name on PATH."""
    subprocess.run(["git", "status"], check=True)
'''

# A mutation pragma whose reason runs past column 88, after code that
# fits: the one-line form #1872 records an equivalent mutant in. Built
# by concatenation, or this file's own line would be red on E501.
REASON = "  # pragma: no mutate -- the key is always present in every table read"
PRAGMA = f'''"""A planted helper."""


def read(table: dict[str, str]) -> str:
    """Read a key with a default.

    Returns:
        The key's value.

    """
    return table.get("a", ""){REASON}
'''

# The same pragma after code that is itself past column 88: the
# exemption covers the comment, never the code before it.
WIDE_KEY = "k" * 80
PRAGMA_WIDE = PRAGMA.replace('"a"', f'"{WIDE_KEY}"')

# A test's exact assertion on an empty string, the line PLC1901 would
# have written as `assert not out`.
EMPTY = '''"""A planted test."""


def test_empty(out: str) -> None:
    """Hold an answer to empty."""
    assert out == ""
'''


# A raise with its words at the site, a literal and an f-string, the
# form TRY003 and EM101/EM102 asked to bind to `msg` first.
RAISE = '''"""A planted helper."""


def refuse(path: str) -> None:
    """Refuse a path that is not tracked."""
    if not path:
        raise ValueError("the path is empty, so there is nothing to read here")
    raise ValueError(f"{path} is not tracked by git here")
'''

# A function that returns and raises, under a docstring of one line.
ONE_LINE = '''"""A planted helper."""


def double(a: int) -> int:
    """Return a doubled, refusing a negative."""
    if a < 0:
        raise ValueError(a)
    return a * 2
'''

# A docstring of more than one line, with no `Returns:`.
NO_RETURNS = '''"""A planted helper."""


def double(a: int) -> int:
    """Return a doubled.

    The value is never negative.
    """
    return abs(a) * 2
'''

# A docstring of more than one line, with `Returns:` and no `Raises:`.
NO_RAISES = '''"""A planted helper."""


def double(a: int) -> int:
    """Return a doubled.

    Returns:
        The doubled value.

    """
    if a < 0:
        raise ValueError(a)
    return a * 2
'''

# An autouse fixture: `pytest-fixture-autouse` is a preview rule, on
# only because the config names it.
AUTOUSE = '''"""A planted fixture."""

import pytest


@pytest.fixture(autouse=True)
def quiet() -> None:
    """Quiet the run."""
'''


def check(
    source: str, *, env: support.Env, name: str = "helper.py"
) -> subprocess.CompletedProcess[str]:
    """Run ruff with the delivered config on one planted file, named `name`.

    Returns:
        The finished ruff process, both streams captured.

    """
    with tempfile.TemporaryDirectory() as tmp:
        # A package, or the clean row is red on implicit-namespace-package.
        (Path(tmp) / "__init__.py").write_text("")
        # Resolved: ruff matches a directory's glob on the real path, and
        # the Mac's temporary directory is reached through a link.
        root = Path(tmp).resolve()
        planted = root / name
        if planted.parent != root:
            planted.parent.mkdir()
            (planted.parent / "__init__.py").write_text("")
        planted.write_text(source)
        return subprocess.run(
            ["ruff", "check", "--config", str(CONFIG), "--no-cache", str(planted)],
            cwd=tmp,
            env=env(),
            capture_output=True,
            text=True,
        )


# The shell rule stays on; the rules code cannot pass are off.
def test_shell_true_is_red_by_name(env: support.Env) -> None:
    """S602: a command line through a shell is a finding."""
    done = check(SHELL, env=env)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "subprocess-popen-with-shell-equals-true" in done.stdout


def test_a_partial_path_needs_no_comment(env: support.Env) -> None:
    """S607 is off: a tool started by its bare name is clean (#2460)."""
    done = check(PARTIAL, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "start-process-with-partial-path" not in done.stdout


def test_a_given_argument_needs_no_comment(env: support.Env) -> None:
    """S404 and S603 are off: the import and the call are clean."""
    done = check(CLEAN, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "suspicious-subprocess-import" not in done.stdout
    assert "subprocess-without-shell-equals-true" not in done.stdout


def test_exec_with_an_absolute_path_needs_no_comment(env: support.Env) -> None:
    """S606 is off: `os.execve` with an absolute path is clean (#2313)."""
    done = check(EXEC, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "start-process-with-no-shell" not in done.stdout


# A pragma's reason is left out of a line's width; the code is not.
def test_a_pragma_reason_runs_past_the_line_limit(env: support.Env) -> None:
    """E501 leaves a trailing `# pragma:` out of the width (#2428)."""
    done = check(PRAGMA, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "line-too-long" not in done.stdout


def test_code_before_a_pragma_is_still_held_to_the_limit(env: support.Env) -> None:
    """E501: code past column 88 before a pragma is a finding."""
    done = check(PRAGMA_WIDE, env=env)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "line-too-long" in done.stdout


# PLC1901 is off for test files only (#2602).
def test_an_empty_string_compared_in_a_test_is_clean(env: support.Env) -> None:
    """PLC1901 is off in `test_*.py`: `assert out == ""` is clean."""
    done = check(EMPTY, env=env, name="test_x.py")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "compare-to-empty-string" not in done.stdout


def test_an_empty_string_compared_elsewhere_is_red(env: support.Env) -> None:
    """PLC1901 stays on outside test files: the same line is red."""
    done = check(EMPTY, env=env, name="x.py")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "compare-to-empty-string" in done.stdout


# A helper a suite shares asserts as its rows do (#2706).
ASSERTS = '''"""A planted helper."""


def checked(status: int) -> None:
    """Hold a status to zero."""
    assert status == 0
'''


def test_an_assert_in_a_tests_helper_is_clean(env: support.Env) -> None:
    """S101 is off under `tests/`: a shared helper asserts as a row does."""
    done = check(ASSERTS, env=env, name="tests/helper.py")
    assert done.returncode == 0, done.stdout + done.stderr


def test_an_assert_outside_the_tests_is_red(env: support.Env) -> None:
    """S101 stays on everywhere else: the same assert is red, by name."""
    done = check(ASSERTS, env=env)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "assert: Use of `assert` detected" in done.stdout


# A conftest registers a package's asserts before importing it (#2706).
REGISTERS = '''"""A planted conftest."""

import pytest

pytest.register_assert_rewrite("pkg")

import pkg

ITEMS = pkg.__name__
'''


def test_an_import_after_registering_in_a_conftest_is_clean(
    env: support.Env,
) -> None:
    """E402 is off in `conftest.py`: the import follows the registration."""
    done = check(REGISTERS, env=env, name="conftest.py")
    assert done.returncode == 0, done.stdout + done.stderr


def test_an_import_after_code_elsewhere_is_red(env: support.Env) -> None:
    """E402 stays on everywhere else: the same import is red, by name."""
    done = check(REGISTERS, env=env)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "module-import-not-at-top-of-file" in done.stdout


# A raise carries its words; one-line docstrings owe no sections (#2746).
def test_a_message_at_the_raise_is_clean(env: support.Env) -> None:
    """TRY003, EM101 and EM102 are off: no `msg` before a raise."""
    done = check(RAISE, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "raise-exception-with-message" not in done.stdout
    assert "string-literal-in-exception" not in done.stdout
    assert "f-string-in-exception" not in done.stdout


def test_a_one_line_docstring_owes_no_sections(env: support.Env) -> None:
    """`ignore-one-line-docstrings`: a one-line docstring is clean."""
    done = check(ONE_LINE, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "missing-docstring-returns-section" not in done.stdout
    assert "undocumented-raised-exception" not in done.stdout


def test_a_longer_docstring_owes_its_returns(env: support.Env) -> None:
    """DOC201 stays on for a docstring of more than one line."""
    done = check(NO_RETURNS, env=env)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "missing-docstring-returns-section" in done.stdout


def test_a_longer_docstring_owes_its_raises(env: support.Env) -> None:
    """DOC501 stays on for a docstring of more than one line."""
    done = check(NO_RAISES, env=env)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "undocumented-raised-exception" in done.stdout


def test_a_named_preview_rule_fires(env: support.Env) -> None:
    """A preview rule the config names is on: an autouse fixture is red."""
    done = check(AUTOUSE, env=env, name="conftest.py")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "pytest-fixture-autouse" in done.stdout
