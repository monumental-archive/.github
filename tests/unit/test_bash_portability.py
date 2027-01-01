r"""Table tests for lint:bash-portability, belt/bash_portability.py (#1911, #2706).

Each row plants workflows, actions and shell files (a mise task file
among them, #2189) in a tree it tracks, calls the command's `main` there,
ended as the launcher ends it, and asserts the exit status and every line of the
bash 4+ message: each forbidden form, the near misses that are not one,
comment lines (no hit, and numbered), several hits in one file and
across files, a tracked path that is not a regular file, the `printf %b`
expansion the message went through (escapes, `\c`, a NUL, an unknown
escape), an unguarded EXIT trap (belt/exit_trap.py's finding, red alone
or beside the syntax), a file that is not UTF-8, a shfmt that fails,
refused in its words, one a signal ended, no shfmt, the shell files of
two invocations, a vendored script, and the usage error. With nothing to
check, or nothing tracked, it skips. The shell files are the real
shfmt's answer.
"""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import bash_portability, findings, launcher, tool_run
from tests.support import machine
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:bash-portability"
HEAD = f"{TASK}: bash 4+ syntax found (macOS ships 3.2):"
TAIL = [
    "  these pass in CI and fail locally, which is how a script reaches",
    "  a release untested. Use tr, case, or an explicit loop instead.",
]
SKIPPED = ("lint:bash-portability: nothing to check, skipped\n", "")
STEPS = "jobs:\n  a:\n    steps:\n"
SCRIPT = "#!/usr/bin/env bash\nset -eu\n"
TRAP = "trap 'rm -f x' EXIT\n"
NO_SCRIPT = "exit-trap: 0 script(s), every EXIT trap guarded"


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
    """A tree of workflows, actions and shell files, the command run in it."""

    def __init__(self, tree: Path, track: support.Track) -> None:
        """Make the row's tree a repository, with nothing tracked yet."""
        self.tree = tree
        self.track = track
        track(tree)

    def plant(self, rel: str, text: str | bytes, *, tracked: bool = True) -> str:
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
        if tracked:
            self.track(self.tree)
        return rel

    @staticmethod
    def run() -> int:
        """Run the command, ended as the launcher ends it.

        Returns:
            Its status.

        """
        return launcher.ended(lambda: bash_portability.main([]))


@pytest.fixture
def planted(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Planted:
    """Give each row its own tree, entered, under the task's name.

    Returns:
        The row's Planted.

    """
    as_task(TASK)
    monkeypatch.chdir(tmp_path)
    return Planted(tmp_path, track)


def test_nothing_to_check_is_skipped(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No workflow, action or shell file: the task's own skip line, and 0."""
    planted.plant("README.md", "hi\n")
    assert (planted.run(), capfd.readouterr()) == (0, SKIPPED)


def test_nothing_tracked_is_skipped(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No file tracked at all: shfmt is handed nothing, and it skips."""
    assert (planted.run(), capfd.readouterr()) == (0, SKIPPED)


def test_untracked_files_are_never_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Offending files git does not track: still a skip."""
    planted.plant("a.sh", SCRIPT + "mapfile -t x\n", tracked=False)
    planted.plant(".github/workflows/ci.yml", "x: ${a,,}\n", tracked=False)
    assert (planted.run(), capfd.readouterr()) == (0, SKIPPED)


def test_a_clean_tree_is_counted(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Workflows and shell files counted, a task file among them (#2189)."""
    planted.plant(".github/workflows/ci.yml", "jobs: {}\n")
    planted.plant("a.sh", SCRIPT + "echo ok\n")
    planted.plant("mise-tasks/a", SCRIPT + "true\n")
    planted.plant("README.md", "not shell\n")
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out.splitlines() == [
        "exit-trap: 2 script(s), every EXIT trap guarded",
        clean(3),
    ]


def test_hits_workflows_first(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow's hit and a shell file's, workflows first."""
    planted.plant("b.sh", SCRIPT + "declare -A m\n")
    planted.plant(".github/workflows/ci.yml", STEPS + "      - run: echo ${x^^}\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red(
        "  .github/workflows/ci.yml: 4:echo ${x^^}",
        "  b.sh: 3:declare -A m",
    )


def test_an_actions_run_block_is_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A step in an action runs in its caller's job, a Mac's included (#3124)."""
    action = planted.plant(
        ".github/actions/x/action.yml",
        "runs:\n  using: composite\n  steps:\n    - shell: bash\n"
        "      run: |\n        echo ${v,,}\n",
    )
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, out.splitlines()) == (bash_portability.EXIT_RED, [NO_SCRIPT])
    assert err.splitlines() == red(f"  {action}: 6:echo ${{v,,}}")


def test_bash_4_syntax_in_a_workflows_prose_is_no_finding(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A job's name and an input's description are no shell (#3488)."""
    planted.plant(
        ".github/workflows/a.yml",
        "on:\n  workflow_call:\n    inputs:\n      v:\n"
        "        description: never mapfile x\n"
        "jobs:\n  a:\n    name: no ${v,,} here\n    steps:\n      - run: true\n",
    )
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out.splitlines() == [NO_SCRIPT, clean(1)]


@pytest.mark.parametrize(
    ("value", "line"),
    [
        pytest.param("echo ${v,,}", 4, id="on one line"),
        pytest.param(
            "|\n          # no ${v,,}\n\n          echo ${v,,}", 7, id="literal"
        ),
        pytest.param(">\n          echo\n          ${v,,}", 5, id="folded"),
    ],
)
def test_bash_4_syntax_in_a_run_value_is_at_the_files_line(
    value: str, line: int, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Comment lines are no hit, and are counted: the number is the file's (#3488)."""
    rel = planted.plant(".github/workflows/a.yml", f"{STEPS}      - run: {value}\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red(f"  {rel}: {line}:echo ${{v,,}}")


def test_another_language_and_an_alias_are_not_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A Python step is no shell; an alias is read once, at its anchor (#3488)."""
    rel = planted.plant(
        ".github/workflows/a.yml",
        STEPS
        + "      - shell: python\n        run: mapfile x\n"
        + "      - run: &x mapfile y\n      - run: *x\n",
    )
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red(f"  {rel}: 6:mapfile y")


def test_a_vendored_script_is_never_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """vendor/ is upstream's code: tracked, offending, and still a skip."""
    planted.plant("vendor/x/a.sh", SCRIPT + "mapfile -t x\n")
    assert (planted.run(), capfd.readouterr()) == (0, SKIPPED)


def test_every_invocation_s_names_are_judged_as_spelled(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One file an invocation: both are read, a name with a space whole."""
    monkeypatch.setattr(tool_run, "capacity", lambda: 0)
    planted.plant("a b.sh", SCRIPT + "mapfile x\n")
    planted.plant("c.sh", SCRIPT + "mapfile y\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red("  a b.sh: 3:mapfile x", "  c.sh: 3:mapfile y")


def test_a_shfmt_a_signal_ends_is_128_and_its_number(
    planted: Planted,
    tmp_path_factory: pytest.TempPathFactory,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its own status, read as the shell reads it, and no words where it has none."""
    planted.plant("a.sh", SCRIPT)
    path = support.git_only(tmp_path_factory.mktemp("bin"))
    stub = Path(path) / "shfmt"
    stub.write_text("#!/bin/sh\nkill -TERM $$\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", path)
    assert (planted.run(), capfd.readouterr()) == (
        128 + 15,
        ("", f"{TASK}: shfmt: could not name the shell files:\n"),
    )


def test_no_shfmt_is_refused_by_name(
    planted: Planted,
    tmp_path_factory: pytest.TempPathFactory,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One line naming the tool, and the shell's 127; no traceback."""
    planted.plant("a.sh", SCRIPT)
    monkeypatch.setenv("PATH", support.git_only(tmp_path_factory.mktemp("bin")))
    assert (planted.run(), capfd.readouterr()) == (
        127,
        ("", f"{TASK}: shfmt: No such file or directory\n"),
    )


def test_a_tracked_file_gone_from_the_disk_is_passed_over(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No regular file, so shfmt is not handed it: the others are judged."""
    planted.plant("a.sh", SCRIPT)
    (planted.tree / planted.plant("gone.sh", SCRIPT)).unlink()
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out.splitlines()[-1] == clean(1)


def test_a_shfmt_that_fails_is_refused_in_its_words(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A script it may not open: its status, and the reason it gives."""
    machine.seal(planted.tree / planted.plant("task", SCRIPT))
    assert (planted.run(), capfd.readouterr()) == (
        1,
        (
            "",
            (
                f"{TASK}: shfmt: could not name the shell files:\n"
                "  open task: permission denied\n"
            ),
        ),
    )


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
    planted: Planted, line: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every bash 4 form, on its own line."""
    planted.plant("a.sh", SCRIPT + line + "\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red(f"  a.sh: 3:{line}")


def test_near_misses_are_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Bash 3 forms that look alike: not named."""
    planted.plant(
        "a.sh",
        SCRIPT
        + "".join(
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
        ),
    )
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out.splitlines()[-1] == clean(1)


def test_comments_are_no_hit_and_are_numbered(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A comment naming a form is no hit, and the lines below keep their number."""
    planted.plant("a.sh", SCRIPT + "# never ${v,,}\n  # nor mapfile x\n\necho ${v^}\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red("  a.sh: 6:echo ${v^}")


def test_hits_across_workflows(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two workflows with a hit each: a line each, under its own name."""
    one = planted.plant(".github/workflows/a.yml", STEPS + "      - run: mapfile x\n")
    two = planted.plant(".github/workflows/b.yml", STEPS + "      - run: mapfile y\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red(f"  {one}: 4:mapfile x", f"  {two}: 4:mapfile y")


def test_a_shell_files_finding_names_its_true_line(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two comment lines above a hit on line 5: line 5 (#3488)."""
    planted.plant("a.sh", "#!/usr/bin/env bash\n# one\n# two\nset -eu\nmapfile x\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red("  a.sh: 5:mapfile x")


def test_hits_in_one_file_and_across_files(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A file's first hit carries its name; its others do not."""
    one = planted.plant(
        ".github/workflows/a.yml",
        STEPS + "      - run: echo ${x,}\n      - run: ok\n      - run: echo ${y^}\n",
    )
    two = planted.plant("b.sh", SCRIPT + "mapfile x\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red(
        f"  {one}: 4:echo ${{x,}}", "6:echo ${y^}", f"  {two}: 3:mapfile x"
    )


def test_a_path_that_is_not_a_file_is_passed_over(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tracked workflow that is a link to a directory: never read, nor counted."""
    planted.plant("a.sh", SCRIPT)
    (planted.tree / "dir").mkdir()
    (planted.tree / ".github" / "workflows").mkdir(parents=True)
    (planted.tree / ".github" / "workflows" / "d.yml").symlink_to("../../dir")
    planted.track(planted.tree)
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    guarded = "exit-trap: 1 script(s), every EXIT trap guarded"
    assert out.splitlines() == [guarded, clean(1)]


@pytest.mark.parametrize(
    ("line", "shown"),
    [
        ("echo ${v,,} '\\t'", ["  a.sh: 3:echo ${v,,} '\t'"]),
        ("printf '\\101\\x42\\0103' ${v,,}", ["  a.sh: 3:printf 'ABC' ${v,,}"]),
        ("echo ${v,,} \\q \\\\", ["  a.sh: 3:echo ${v,,} \\q \\"]),
        ("echo ${v,,} 'a\\nb'", ["  a.sh: 3:echo ${v,,} 'a", "b'"]),
        ("echo ${v,,} \\n\\n x", ["  a.sh: 3:echo ${v,,} ", " x"]),
        ("echo ${v,,} 'a\\r\\nb'", ["  a.sh: 3:echo ${v,,} 'a\\r", "b'"]),
        ("echo ${v,,} \\u00e9 \\x4g", ["  a.sh: 3:echo ${v,,} é \x04g"]),
        ("echo ${v,,} \\", ["  a.sh: 3:echo ${v,,} \\"]),
    ],
)
def test_escapes_are_expanded(
    planted: Planted, line: str, shown: list[str], capfd: pytest.CaptureFixture[str]
) -> None:
    """Bash's escapes in a hit line expand; an unknown one stays."""
    planted.plant("a.sh", SCRIPT + line + "\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red(*shown)


@pytest.mark.parametrize("stop", ["\\c", "\\0"])
def test_backslash_c_and_nul_end_the_text(
    planted: Planted, stop: str, capfd: pytest.CaptureFixture[str]
) -> None:
    r"""`\c` stops printf, a NUL stops the read: later hits are dropped."""
    planted.plant("a.sh", SCRIPT + f"echo ${{v,,}} x{stop}y\n")
    planted.plant("b.sh", SCRIPT + "mapfile x\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    assert err.splitlines() == red("  a.sh: 3:echo ${v,,} x")


def test_the_expansion_by_itself() -> None:
    r"""Octal past a byte wraps, a big \U stays, \e is escape."""
    assert bash_portability.expand("\\777\\e\\E") == "\udcff\x1b\x1b"
    assert bash_portability.expand("\\UFFFFFFFF") == "\\UFFFFFFFF"
    assert bash_portability.expand("\\u") == "\\u"
    assert bash_portability.expand("\\a\\b\\f\\r\\v") == "\a\b\f\r\v"


def test_an_unguarded_trap_is_red_alone(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No bash 4 syntax, an unguarded trap: red, the trap's finding only."""
    planted.plant("a.sh", SCRIPT + TRAP)
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, out) == (bash_portability.EXIT_RED, "")
    assert HEAD not in err
    assert f"{TASK}: a.sh" in err


def test_both_halves_red(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """An unguarded trap and bash 4 syntax: both findings, the trap's first."""
    planted.plant("a.sh", SCRIPT + TRAP + "mapfile x\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_RED
    head, _, rest = err.partition(HEAD + "\n")
    assert f"{TASK}: a.sh" in head
    assert [HEAD, *rest.splitlines()] == red("  a.sh: 4:mapfile x")


def test_a_workflow_no_parser_reads_is_refused_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tab for indentation: the parser's words, exit 2 (#3452)."""
    rel = planted.plant(".github/workflows/a.yml", "jobs:\n\tx: mapfile x\n")
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, out) == (bash_portability.EXIT_ERROR, "")
    assert err.startswith(f"{TASK}: {rel}: Error: ")


def test_a_workflow_not_utf8_is_refused_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow that is not UTF-8: exit 2, by name (#3452)."""
    rel = planted.plant(".github/workflows/a.yml", b"x: \xff\nmapfile x\n")
    assert (planted.run(), capfd.readouterr()) == (
        bash_portability.EXIT_ERROR,
        ("", f"{TASK}: {rel}: not UTF-8: byte 3 cannot be decoded\n"),
    )


def test_a_script_not_utf8_is_refused_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A shell file exit_trap.py cannot decode: exit 2, by name."""
    rel = planted.plant("a.sh", b"#!/bin/bash\n\xff\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == bash_portability.EXIT_ERROR
    assert err == f"{TASK}: {rel}: not UTF-8: byte 12 cannot be decoded\n"


def test_a_script_that_cannot_be_read_is_refused_by_name(tmp_path: Path) -> None:
    """A directory among the scripts: the refusal names it, exit 2."""
    with pytest.raises(findings.RefusedError, match="Is a directory") as refused:
        bash_portability.traps([str(tmp_path)])
    assert (refused.value.subject, refused.value.status) == (
        str(tmp_path),
        bash_portability.EXIT_ERROR,
    )


def test_a_file_that_cannot_be_read_is_named(tmp_path: Path) -> None:
    """A directory read as a file: the refusal names it, exit 2."""
    with pytest.raises(findings.RefusedError) as refused:
        bash_portability.read(tmp_path)
    assert str(refused.value).startswith("cannot be read: "), refused
    assert (refused.value.subject, refused.value.status) == (
        str(tmp_path),
        bash_portability.EXIT_ERROR,
    )


def test_workflows_alone_are_counted(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Workflows and no shell file: the workflows are counted, clean."""
    planted.plant(".github/workflows/a.yml", "on: push\n")
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out.splitlines() == [NO_SCRIPT, clean(1)]


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(["a.sh"], "unrecognized arguments: a.sh", id="a file"),
        pytest.param(["--scripts"], "unrecognized arguments: --scripts", id="a list"),
    ],
)
def test_a_bad_call_is_a_usage_error(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """It takes no file and no list: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        bash_portability.main(argv)
    _out, err = capfd.readouterr()
    assert ended.value.code == 2
    assert err.startswith("usage: belt bash-portability "), err
    assert err.splitlines()[-1] == f"belt bash-portability: error: {error}"


# The expansion's pieces one by one, each failing fast if wrong (#1872).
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
    """A line is a line, a final newline after it or not."""
    assert bash_portability.shown("a.sh", bash_portability.syntax(text)) == want
