"""The shell writer of workflow commands, and the law over the shell (#1660).

Rows for `mise/workflow-command.sh`, run under bash: what each function
writes for a message carrying a newline, a CR or a `%` (the escape bash
3.2 gets wrong when the `%` is unquoted), and for several arguments.

The law, read line by line from every tracked script, workflow step and
task body in the canon (listed through repo_support.tracked, #1618), the
function file excepted:

1. A quoted string that begins a workflow command (`::name::` or
   `::name `) expands nothing inside its quotes: no `$` or backtick in
   double quotes, no `{` in a Python f-string, no jq interpolation or printf
   `%s` in single quotes. Outside text goes through `org_error` and its
   siblings, which escape it.
2. In a script, step or task that prints a workflow command, text with
   an expansion in it reaches the log only through the writer's
   functions (`org_error` … `org_say`, the plain line), or as
   an argument to a `printf` whose format is a literal whose conversions
   are all `%q` (bash writes the value as one shell word: a newline
   comes out escaped, on the same line). A raw value with a
   newline would begin a line of its own, which the runner reads as a
   command if it looks like one. Text written to a file, a pipe, a
   command substitution or a `{ … } >> file` group is not the log.

The rules' readers, and their rows on each shape, are
tests/unit/test_workflow_command_sh.py's.
"""

import subprocess
from pathlib import Path

from belt import workflow_yaml
from tests.repo import support as repo_support
from tests.unit.test_workflow_command_sh import (
    PRINTS,
    grouped,
    rule_one,
    rule_two,
)

CANON = repo_support.CANON
WRITER = CANON / "mise" / "workflow-command.sh"
SKIP = {"vendor", "testdata"}


def bash(script: str) -> str:
    """Run a script with the writer sourced.

    Returns:
        Its standard output.

    """
    done = subprocess.run(
        ["bash", "-c", f'. "{WRITER}"\n{script}'],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def run_units(path: Path) -> list[list[tuple[int, str]]]:
    """Read every `run:` value of a workflow or an action, as rule 2's units.

    Each value is the text bash receives, read by workflow_yaml (#1840),
    so a flow, quoted or one-line `run:` is a unit as a block is. A
    block's lines are numbered from the line after its header; a folded
    block is numbered from its first line.

    Returns:
        Each value's numbered lines.

    """
    out = []
    for run in workflow_yaml.runs(path):
        first = run.line + 1 if run.style in {"literal", "folded"} else run.line
        out.append([(first + i, ln) for i, ln in enumerate(run.text.split("\n"))])
    return out


def units(path: Path, text: str) -> list[list[tuple[int, str]]]:
    """Split a file into the units rule 2 reads: tasks or a script.

    Returns:
        Each unit's numbered lines.

    """
    lines = list(enumerate(text.split("\n"), 1))
    out: list[list[tuple[int, str]]] = []
    if path.suffix == ".toml":
        current: list[tuple[int, str]] = []
        for n, line in lines:
            if line.startswith("[tasks."):
                out.append(current)
                current = []
            current.append((n, line))
        return [*out, current]
    return [lines]


def held_files(root: Path) -> list[Path]:
    """List the shell the law reads: scripts, workflows, actions, task bodies.

    Returns:
        Each tracked file, relative to the root, less vendored and
        test-data trees and the writer itself.

    """
    names = repo_support.tracked(
        root, "*.sh", "mise/config.toml", "mise.toml", ".github/*.yml", ".github/*.yaml"
    )
    return [
        Path(name)
        for name in names
        if Path(name) != Path("mise/workflow-command.sh")
        and not SKIP.intersection(Path(name).parts)
    ]


def findings(root: Path) -> list[str]:
    """Hold every shell file below `root` to both rules.

    Returns:
        `file:line rule` for each line that breaks one.

    """
    out: list[str] = []
    for rel in held_files(root):
        text = (root / rel).read_text()
        yaml = rel.suffix in {".yml", ".yaml"}
        for unit in run_units(root / rel) if yaml else units(rel, text):
            code = [(n, ln) for n, ln in unit if not ln.lstrip().startswith("#")]
            prints = any(PRINTS.search(ln) for _, ln in code)
            to_a_file = grouped(code)
            for n, line in code:
                if rule_one(line):
                    out.append(f"{rel}:{n} 1")
                elif prints and n not in to_a_file and rule_two(line):
                    out.append(f"{rel}:{n} 2")
    return out


# What the shell writer prints, one line each time.
def test_a_newline_cannot_begin_a_second_command() -> None:
    """#1660's row, in bash: a newline and a command are one line."""
    assert bash("org_error $'a\\n::error::b'") == "::error::a%0A::error::b\n"


def test_percent_is_replaced_never_appended() -> None:
    """The bash 3.2 trap: an unquoted `%` after `//` is the end anchor."""
    assert bash("org_warning $'50% of 1%\\r'") == "::warning::50%25 of 1%25%0D\n"


def test_arguments_join_as_echo_joins_them() -> None:
    """Several arguments are one message, one space apart."""
    assert bash("org_notice a 'b c' d") == "::notice::a b c d\n"


def test_mask_group_and_endgroup() -> None:
    """The mask and the group escape too; endgroup is bare."""
    assert (
        bash("org_mask $'s3cr\\net'; org_group $'log\\n::x::'; org_endgroup")
        == "::add-mask::s3cr%0Aet\n::group::log%0A::x::\n::endgroup::\n"
    )


# org_say: the plain line, one line whatever the text holds.
def test_a_newline_and_a_command_stay_on_one_line() -> None:
    """LF and CR are written as the two characters backslash-n and backslash-r."""
    out = bash("org_say $'a\\n::error::x\\r'")
    assert out == "a\\n::error::x\\r\n"
    assert len(out.splitlines()) == 1


def test_a_leading_command_is_broken() -> None:
    """`::` first on the line, after any blanks, gets a backslash."""
    assert (
        bash(
            "org_say '::error::x'; org_say '  ::error::x';"
            " org_say $'\\t::error::x'; org_say $'\\xc2\\xa0::error::x'"
        )
        == "\\::error::x\n  \\::error::x\n\t\\::error::x\n\u00a0\\::error::x\n"
    )


def test_the_legacy_form_is_broken_anywhere() -> None:
    """Every `##[` is written with a backslash; a mid-line `::` is left alone."""
    assert (
        bash("org_say 'see ##[error]x'; org_say 'see ::error:: below'")
        == "see ##\\[error]x\nsee ::error:: below\n"
    )


def test_the_callers_locale_is_kept() -> None:
    """The function's C locale is its own."""
    assert (
        bash('LC_ALL=en_US.UTF-8; org_say x > /dev/null; echo "${LC_ALL}"')
        == "en_US.UTF-8\n"
    )


def test_readable_text_is_unchanged() -> None:
    """Spaces, brackets, commas and quotes print as they are."""
    assert (
        bash("org_say 'chore: release v1.1.0' '[16, 17]' \"it's 100%\"")
        == "chore: release v1.1.0 [16, 17] it's 100%\n"
    )


# No shell line writes outside text into a command unescaped.
def test_the_tree_keeps_both_rules() -> None:
    """Every finding is a site to route through the writer."""
    assert findings(CANON) == []


def test_percent_q_keeps_a_newline_and_a_command_on_one_line() -> None:
    """End to end: a literal command, then a detail line, is two lines."""
    out = bash(
        "v=$'a\\n::error::x'\n"
        'echo "::error::a literal command"\n'
        "printf '  planned: %q\\n' \"${v}\""
    )
    assert out.splitlines() == [
        "::error::a literal command",
        "  planned: $'a\\n::error::x'",
    ]
