"""Planted rows for the delivered ruff config's subprocess rules (#1838).

Two more rows pin the mutation pragma's width (#2428): a trailing
`# pragma: no mutate -- <reason>` is left out of E501's count, and
code before it is not.

Two pin PLC1901's scope (#2602): a test asserts the exact outcome, so
`assert out == ""` is clean in a test file, where `not out` would pass
on `None`, and the same line is red in any other file.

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

from tests import support

CONFIG = support.MISE / "ruff.toml"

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
        planted = Path(tmp) / name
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
