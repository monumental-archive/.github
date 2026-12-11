"""How the release-job law reads a helper's calls and a step (#1333, #2706).

A Python helper is read through its syntax tree alone (#1903): a tool
named in a comment, a message, a variable or a function runs nothing;
a subprocess argv and an import are what the tree says runs. A
commented block header hides no body (#1837). These rows call the
readers, `belt.python_runs` and `belt.workflow_yaml`, in process; the
law itself, every release job held to the tools it calls, is
tests/repo/release/test_job_installs.py's.
"""

import ast
from typing import TYPE_CHECKING

import pytest

from belt import decoded, python_runs, workflow_yaml
from belt.python_runs import python_code

if TYPE_CHECKING:
    from pathlib import Path


def test_an_inline_suppression_is_not_a_call() -> None:
    """Measured on #1490: `# ruff: ignore[...]` after the code."""
    helper = (
        "import subprocess\n"
        'subprocess.run(["git", "status"], check=True)'
        "  # ruff: ignore[start-process-with-partial-path]\n"
    )
    expected: set[str] = {"git", "subprocess"}
    assert expected == python_code(helper).commands


def test_a_hash_inside_a_string_is_code() -> None:
    """A `#` in a string literal is not a comment; the argv stays whole."""
    line = 'subprocess.run(["sh", "-c", "echo # not a comment"])  # a comment'
    runs = python_code(f"import subprocess\n{line}\n")
    run: set[str] = {"sh", "subprocess"}
    argv: list[str] = ["sh", "-c", "echo # not a comment"]
    assert run == runs.commands
    assert argv == runs.tasks


def test_an_unreadable_helper_fails_by_name() -> None:
    """Never "calls nothing" for a helper the parser cannot read."""
    with pytest.raises(
        ValueError, match=r"^release/broken\.py: the parser cannot read it \("
    ):
        python_code('import subprocess\nx = """unterminated\n', "release/broken.py")


def test_every_import_form_is_read() -> None:
    """An aliased module and an imported function, all four calls."""
    helper = (
        "import subprocess as sp\n"
        "from subprocess import Popen as Spawn, check_call\n"
        'sp.run(["one"])\nsp.check_output(("two", "x"))\n'
        'check_call(args=["three"])\nSpawn("four x")\n'
    )
    expected: set[str] = {"one", "two", "three", "four"}
    assert expected == python_runs.calls(ast.parse(helper))


@pytest.mark.parametrize(
    ("helper", "expected"),
    [
        ('X = ["cargo", "llvm-cov", "report"]\n', {"cargo", "cargo-llvm-cov"}),
        ('X = ("cargo", "--locked")\n', {"cargo"}),
        ('X = ["cargo", "Two words"]\n', {"cargo"}),
        ('X = ["git", "status"]\n', {"git"}),
    ],
    ids=["plugin", "a flag", "prose", "not cargo"],
)
def test_a_cargo_subcommand_is_its_plugin(helper: str, expected: set[str]) -> None:
    """`["cargo", "llvm-cov", …]` calls cargo-llvm-cov, as shell's form does."""
    assert expected == python_runs.calls(ast.parse(helper))


def test_a_commented_header_is_read(tmp_path: Path) -> None:
    """A `run: | # zizmor: ...` step is read whole."""
    path = tmp_path / "action.yml"
    path.write_text(
        "name: x\nruns:\n  using: composite\n  steps:\n"
        "    - name: Install\n      shell: bash\n"
        "      run: | # zizmor: ignore[github-env]\n"
        "        set -euo pipefail\n"
        "        echo ok\n"
    )
    runs = decoded.as_object(workflow_yaml.document(path)["runs"], "runs")
    found = [s for s in workflow_yaml.steps(runs) if s.get("name") == "Install"]
    assert len(found) == 1
    assert found[0]["run"] == "set -euo pipefail\necho ok\n"
