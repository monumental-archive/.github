r"""Table tests for lint:bash-portability and its helper (#1911).

Each row plants workflows and shell files (a mise task file among
them, #2189) and asserts
the exit status and every line of the bash 4+ message: each forbidden
form, the near misses that are not one, comment lines (dropped before
numbering), several hits in one file and across files, a named path
that is not a regular file, the `printf %b` expansion the message went
through (escapes, `\c`, a NUL, an unknown escape), an unguarded EXIT
trap (belt/exit_trap.py's finding, red alone or beside the syntax), a
file that is not UTF-8, and the usage error. Four rows run the task's
own file: the skip, untracked files (never read), a clean tree
counted, and hits end to end; the rest call the helper's `main` in
this process.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import bash_portability
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:bash-portability"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


BELT = support.MISE
HEAD = f"{TASK}: bash 4+ syntax found (macOS ships 3.2):"
TAIL = [
    "  these pass in CI and fail locally, which is how a script reaches",
    "  a release untested. Use tr, case, or an explicit loop instead.",
]
SKIPPED = ["lint:bash-portability: nothing to check, skipped"]
SCRIPT = "#!/usr/bin/env bash\nset -eu\n"
TRAP = "trap 'rm -f x' EXIT\n"


def red(*lines: str) -> list[str]:
    """Build the bash 4+ message with some hit lines.

    Each line is given as the shell built it (a file's first hit as
    `  <file>: <n>:<line>`, its later ones as `<n>:<line>`); the writer
    indents each two more.

    Returns:
        Its lines.

    """
    return [HEAD, *(f"  {line}" for line in lines), *TAIL]


def clean(count: int) -> str:
    """Build the clean line for some files.

    Returns:
        The line.

    """
    return f"lint:bash-portability: {count} files clean"


class Planted:
    """A planted git tree."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, task_run: support.TaskRunner
    ) -> None:
        """Plant an empty tree."""
        self.task_run = task_run
        self.make_env = env
        self.tree = tmp_path
        self.env = self.make_env(
            MISE_TASK_NAME=TASK,
            ORG_BELT_DIR=str(BELT),
            ORG_PYTHON=sys.executable,
        )
        subprocess.run(["git", "init", "-q"], cwd=self.tree, env=self.env, check=True)

    def plant(self, rel: str, text: str | bytes, *, track: bool = True) -> str:
        """Write one file, tracked unless asked otherwise.

        Returns:
            Its path from the tree's top.

        """
        path = self.tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        if track:
            subprocess.run(
                ["git", "add", "--", rel], cwd=self.tree, env=self.env, check=True
            )
        return rel

    def enter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stand in the planted tree as the task's main meets it."""
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)

    def script(self, text: str) -> list[str]:
        """Plant one shell file, to be checked alone.

        Returns:
            The arguments that check it.

        """
        return ["--workflows", "--scripts", self.plant("a.sh", text)]

    def task(self) -> subprocess.CompletedProcess[str]:
        """Run the task in the planted tree.

        Returns:
            The finished process.

        """
        as_mise = self.task_run(TASK)
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | as_mise.env,
            capture_output=True,
            text=True,
        )


@fixture
def planted(tmp_path: Path, env: support.Env, task_run: support.TaskRunner) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, env=env, task_run=task_run)


@pytest.mark.belt_child
def test_nothing_to_check_is_skipped(planted: Planted) -> None:
    """No workflow or shell file: skipped, by name."""
    planted.plant("README.md", "hi\n")
    done = planted.task()
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == SKIPPED


@pytest.mark.belt_child
def test_untracked_files_are_never_read(planted: Planted) -> None:
    """Offending files git does not track: still a skip."""
    planted.plant("a.sh", SCRIPT + "mapfile -t x\n", track=False)
    planted.plant(".github/workflows/ci.yml", "x: ${a,,}\n", track=False)
    done = planted.task()
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == SKIPPED


@pytest.mark.belt_child
def test_a_clean_tree_is_counted(planted: Planted) -> None:
    """Workflows and shell files counted, a task file among them (#2189)."""
    planted.plant(".github/workflows/ci.yml", "jobs: {}\n")
    planted.plant("a.sh", SCRIPT + "echo ok\n")
    planted.plant("mise-tasks/a", SCRIPT + "true\n")
    done = planted.task()
    assert done.returncode == 0, done.stderr
    expected = ["exit-trap: 2 script(s), every EXIT trap guarded", clean(3)]
    assert done.stdout.splitlines() == expected


@pytest.mark.belt_child
def test_hits_through_the_task(planted: Planted) -> None:
    """A workflow's hit and a shell file's, workflows first."""
    planted.plant("b.sh", SCRIPT + "declare -A m\n")
    planted.plant(".github/workflows/ci.yml", "run: echo ${x^^}\n")
    done = planted.task()
    assert done.returncode == bash_portability.EXIT_RED
    expected = red(
        "  .github/workflows/ci.yml: 1:run: echo ${x^^}",
        "  b.sh: 2:declare -A m",
    )
    assert done.stderr.splitlines() == expected


@pytest.mark.parametrize(
    "line",
    [
        "echo ${v,,}",
        "echo ${v^^}",
        "echo ${v,}",
        "echo ${v^}",
        "echo ${a[0],,}",
        "echo ${a[@]^}",
        "declare -A m",
        "typeset  -gA m",
        "local x; mapfile -t x < f",
        "readarray\tx",
        "cmd &>> log",
    ],
)
def test_each_form_is_named(
    planted: Planted,
    line: str,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every bash 4 form, on its own line."""
    planted.enter(monkeypatch)
    status = bash_portability.main(planted.script(SCRIPT + line + "\n"))
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red(f"  a.sh: 2:{line}")


def test_near_misses_are_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bash 3 forms that look alike: not named."""
    text = SCRIPT + "".join(
        f"{line}\n"
        for line in (
            "echo ${v:-a,b}",
            "echo ${1,,}",
            "declare -a list",
            "declare -r A=1",
            "my_mapfile x",
            "echo mapfile",
            "cmd &> log",
            "cmd >> log 2>&1",
        )
    )
    planted.enter(monkeypatch)
    status = bash_portability.main(planted.script(text))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines()[-1] == clean(1)


def test_comments_are_dropped_before_numbering(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A comment naming a form is no hit, and numbers skip it."""
    text = SCRIPT + "# never ${v,,}\n  # nor mapfile x\n\necho ${v^}\n"
    planted.enter(monkeypatch)
    status = bash_portability.main(planted.script(text))
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red("  a.sh: 3:echo ${v^}")


def test_hits_in_one_file_and_across_files(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file's first hit carries its name; its others do not."""
    one = planted.plant(".github/workflows/a.yml", "a: ${x,}\nb: ok\nc: ${y^}\n")
    two = planted.plant("b.sh", SCRIPT + "mapfile x\n")
    planted.enter(monkeypatch)
    status = bash_portability.main(["--workflows", one, "--scripts", two])
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    expected = red(f"  {one}: 1:a: ${{x,}}", "3:c: ${y^}", f"  {two}: 2:mapfile x")
    assert err.splitlines() == expected


def test_a_path_that_is_not_a_file_is_counted_unread(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A named directory or a missing path: counted, never read."""
    (planted.tree / "d.yml").mkdir()
    planted.enter(monkeypatch)
    status = bash_portability.main([
        "--workflows",
        ".github/workflows/gone.yml",
        "d.yml",
        "--scripts",
    ])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines()[-1] == clean(2)


@pytest.mark.parametrize(
    ("line", "shown"),
    [
        ("echo ${v,,} '\\t'", ["  a.sh: 2:echo ${v,,} '\t'"]),
        ("printf '\\101\\x42\\0103' ${v,,}", ["  a.sh: 2:printf 'ABC' ${v,,}"]),
        ("echo ${v,,} \\q \\\\", ["  a.sh: 2:echo ${v,,} \\q \\"]),
        ("echo ${v,,} 'a\\nb'", ["  a.sh: 2:echo ${v,,} 'a", "b'"]),
        ("echo ${v,,} \\n\\n x", ["  a.sh: 2:echo ${v,,} ", " x"]),
        ("echo ${v,,} \\u00e9 \\x4g", ["  a.sh: 2:echo ${v,,} é \x04g"]),
        ("echo ${v,,} \\", ["  a.sh: 2:echo ${v,,} \\"]),
    ],
)
def test_escapes_are_expanded(
    planted: Planted,
    line: str,
    shown: list[str],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bash's escapes in a hit line expand; an unknown one stays."""
    planted.enter(monkeypatch)
    status = bash_portability.main(planted.script(SCRIPT + line + "\n"))
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red(*shown)


@pytest.mark.parametrize("stop", ["\\c", "\\0"])
def test_backslash_c_and_nul_end_the_text(
    planted: Planted,
    stop: str,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    r"""`\c` stops printf, a NUL stops the read: later hits are dropped."""
    one = planted.plant("a.sh", SCRIPT + f"echo ${{v,,}} x{stop}y\n")
    two = planted.plant("b.sh", SCRIPT + "mapfile x\n")
    planted.enter(monkeypatch)
    status = bash_portability.main(["--workflows", "--scripts", one, two])
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    expected = red("  a.sh: 2:echo ${v,,} x")
    assert err.splitlines() == expected


@pytest.mark.usefixtures("planted")
def test_the_expansion_by_itself() -> None:
    r"""Octal past a byte wraps, a big \U stays, \e is escape."""
    assert bash_portability.expand("\\777\\e\\E") == "\udcff\x1b\x1b"
    assert bash_portability.expand("\\UFFFFFFFF") == "\\UFFFFFFFF"
    assert bash_portability.expand("\\u") == "\\u"
    assert bash_portability.expand("\\a\\b\\f\\r\\v") == "\a\b\f\r\v"


def test_an_unguarded_trap_is_red_alone(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No bash 4 syntax, an unguarded trap: red, the trap's finding only."""
    planted.enter(monkeypatch)
    status = bash_portability.main(planted.script(SCRIPT + TRAP))
    out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert out == ""
    assert HEAD not in err
    assert f"{TASK}: a.sh" in err


def test_both_halves_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unguarded trap and bash 4 syntax: both findings, the trap's first."""
    planted.enter(monkeypatch)
    status = bash_portability.main(planted.script(SCRIPT + TRAP + "mapfile x\n"))
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    head, _, rest = err.partition(HEAD + "\n")
    assert f"{TASK}: a.sh" in head
    assert [HEAD, *rest.splitlines()] == red("  a.sh: 3:mapfile x")


def test_a_workflow_not_utf8_is_judged_on_its_bytes(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A workflow that is not UTF-8 is read as grep reads it."""
    rel = planted.plant("a.yml", b"x: \xff\nmapfile x\n")
    planted.enter(monkeypatch)
    status = bash_portability.main(["--workflows", rel, "--scripts"])
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red(f"  {rel}: 2:mapfile x")


def test_a_script_exit_trap_cannot_read_is_an_error(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A shell file not UTF-8, or a directory: exit 2."""
    rel = planted.plant("a.sh", b"#!/bin/bash\n\xff\n")
    (planted.tree / "d.sh").mkdir()
    for name, said in (
        (rel, f"{TASK}: {rel}: not UTF-8: byte 12 cannot be decoded\n"),
        ("d.sh", f"{TASK}: belt/exit_trap.py cannot read a file:"),
    ):
        planted.enter(monkeypatch)
        status = bash_portability.main(["--scripts", name])
        _out, err = capfd.readouterr()
        assert status == bash_portability.EXIT_ERROR
        assert err.startswith(said), err


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(["a.sh"], "unrecognized arguments: a.sh", id="a file unnamed"),
        pytest.param(["--"], "unrecognized arguments: --", id="a separator"),
    ],
)
def test_a_bad_call_is_a_usage_error(
    planted: Planted,
    argv: list[str],
    error: str,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A file no option names: argparse's exit 2 and its error."""
    planted.enter(monkeypatch)
    with pytest.raises(SystemExit) as ended:
        bash_portability.main(argv)
    _out, err = capfd.readouterr()
    assert ended.value.code == bash_portability.EXIT_ERROR
    assert err.startswith("usage: belt bash-portability "), err
    assert err.splitlines()[-1] == f"belt bash-portability: error: {error}"


# The expansion's pieces one by one, each failing fast if wrong (#1872).
def test_a_file_that_cannot_be_read_is_named(tmp_path: Path) -> None:
    """A directory read as a file: the refusal names it."""
    with pytest.raises(ValueError, match="cannot be read") as refused:
        bash_portability.read(tmp_path)
    assert str(refused.value).startswith(f"{tmp_path}: cannot be read: "), refused


@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param("ab", "ab", id="plain text"),
        pytest.param("\\tc", "\tc", id="an escape, then a c"),
        pytest.param("\\177\\200", "\x7f\udc80", id="the last ASCII, the first byte"),
        pytest.param("\\1234", "S4", id="an octal escape stops at three digits"),
        pytest.param("\\xff", "\udcff", id="a hex escape is a byte"),
        pytest.param("\\U0010FFFF", "\U0010ffff", id="the last code point"),
    ],
)
def test_the_expansion_of_each_form(text: str, want: str) -> None:
    """Each form expands as bash 5's `printf %b` expands it."""
    assert bash_portability.expand(text) == want


@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param("x\\ty", "x\ty", id="a simple escape"),
        pytest.param("x\\qy", "x\\qy", id="an unknown escape"),
        pytest.param("x\\01011", "xA1", id="a zero-led octal"),
        pytest.param("x\\1011", "xA1", id="an octal"),
        pytest.param("x\\0y", "x\0y", id="a bare zero"),
        pytest.param("x\\x41y", "xAy", id="two hex digits"),
        pytest.param("x\\x4y", "x\x04y", id="one hex digit"),
        pytest.param("x\\xy", "x\\xy", id="no hex digit"),
        pytest.param("x\\u00e9y", "xéy", id="a code point"),
        pytest.param("x\\U00110000y", "x\\U00110000y", id="past Unicode"),
        pytest.param("x\\\\cy", "x\\cy", id="an escaped backslash, then c"),
        pytest.param("x\\cy\\cz", "x", id="the first c stops the text"),
        pytest.param("x\\", "x\\", id="a backslash at the end"),
    ],
)
def test_an_escape_ends_after_what_it_read(text: str, want: str) -> None:
    """Each escape among other text, the text after it read as text."""
    assert bash_portability.expand(text) == want


@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param("mapfile x", "\n  a.sh: 1:mapfile x", id="no final newline"),
        pytest.param(
            "mapfile x\n\nmapfile y",
            "\n  a.sh: 1:mapfile x\n3:mapfile y",
            id="a blank line inside",
        ),
    ],
)
def test_the_last_line_counts_without_a_newline(text: str, want: str) -> None:
    """Only an empty last line, a final newline's, is dropped."""
    assert bash_portability.hits("a.sh", text) == want


def test_a_path_that_is_no_file_does_not_end_the_decoding(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory first, then a file not UTF-8: the file is still named."""
    (planted.tree / "d.sh").mkdir()
    rel = planted.plant("a.sh", b"#!/bin/bash\n\xff\n")
    planted.enter(monkeypatch)
    status = bash_portability.traps(["d.sh", rel])
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_ERROR
    assert err == f"{TASK}: {rel}: not UTF-8: byte 12 cannot be decoded\n"


def test_no_scripts_named_is_none(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Workflows alone, no --scripts: the workflows are counted, clean."""
    rel = planted.plant("a.yml", "on: push\n")
    planted.enter(monkeypatch)
    status = bash_portability.main(["--workflows", rel])
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out.splitlines()[-1] == clean(1)


def test_the_help_names_the_command_and_its_lists(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is argparse's, with each list's metavar."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        bash_portability.main(["--help"])
    out, _err = capfd.readouterr()
    assert ended.value.code == 0
    assert out == (
        "usage: belt bash-portability [-h] [--workflows [WORKFLOW ...]]"
        " [--scripts [SCRIPT ...]]\n\n"
        "Check the workflows and shell files, then their EXIT traps\n\n"
        "options:\n"
        "  -h, --help            show this help message and exit\n"
        "  --workflows [WORKFLOW ...]\n"
        "  --scripts [SCRIPT ...]\n"
    )
