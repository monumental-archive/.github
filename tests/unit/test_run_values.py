"""Table tests for the one reader of `run:` values (#1846, #3098).

What a value's record holds: its line, style, text, source, interpreter
and step name, read from a planted workflow or action.
"""

import re
from typing import TYPE_CHECKING

import pytest

from belt import run_values, shell_ceiling, workflow_yaml
from tests.support.shell_lints import action, folded, read_runs, workflow

if TYPE_CHECKING:
    from pathlib import Path


A_FOLDED_BLOCK_IS_WEIGHED_BY_ITS_LINES_ROWS = [
    ("a\nb", 2),
    ("a\n\nb", 2),
    ("a\n  b\nc", 3),
    ("# c\na\nb", 2),
]


@pytest.mark.parametrize(("body", "lines"), A_FOLDED_BLOCK_IS_WEIGHED_BY_ITS_LINES_ROWS)
def test_a_folded_block_is_weighed_by_its_lines(
    tmp_path: Path, body: str, lines: int
) -> None:
    """Folding joins lines; the ceiling counts the ones the file holds."""
    p = tmp_path / "action.yml"
    p.write_text(action(">", body) + "    - run: echo b\n")
    found = list(run_values.runs(p))
    assert shell_ceiling.weight(found[0].source) == lines
    assert found[1].source == "echo b\n"


def test_every_header_is_counted() -> None:
    """Each indicator form, and a trailing comment, reaches the ceiling."""
    for header in ["|", "|-", "|+", "|2", "|2-", "|-2", ">", ">-", ">+", ">2"]:
        style = run_values.LITERAL if header.startswith("|") else run_values.FOLDED
        for comment in ["", " # zizmor: ignore[github-env]"]:
            [run] = read_runs(workflow(folded("H", 16, header + comment)))
            assert (run.style, shell_ceiling.weight(run.source)) == (style, 16)


def test_step_names() -> None:
    """Each place a step can carry its name, and places that are not one."""
    rows = [
        ("- name: Plain\n  run: |\n    x\n", "Plain"),
        ("- name: 'Single quoted'\n  run: |\n    x\n", "Single quoted"),
        ('- name: "Double: quoted"\n  run: |\n    x\n', "Double: quoted"),
        ("- name: Commented # note\n  run: |\n    x\n", "Commented"),
        ("- run: |\n    x\n  name: After\n", "After"),
        ("- id: a\n  name: Middle\n  run: |-\n    x\n", "Middle"),
        ("- run: |\n    name: inside\n", None),
        ("- uses: a/b@c\n  with:\n    name: input\n  run: |\n    x\n", None),
        ("- name: First\n  run: |\n    x\n- run: |\n    y\n", "First"),
    ]
    for text, name in rows:
        assert read_runs(workflow(text))[0].name == name
    second = read_runs(workflow(rows[-1][0]))[1]
    assert second.name is None


def test_composite_action_steps() -> None:
    """A composite action's steps are read at their own indent."""
    text = (
        "runs:\n  using: composite\n  steps:\n"
        "    - name: Act\n      shell: bash\n      run: |\n        x\n"
    )
    [run] = read_runs(text)
    assert (run.name, run.line, run_values.place(run, 0)) == ("Act", 6, 7)


def test_the_shell_key_anywhere_in_the_step() -> None:
    """First on the `- ` line, or after the block: still the step's (#1555).

    Both were read as bash, so a python block went to shfmt and
    shellcheck.
    """
    rows = [
        ("- shell: python\n  run: |\n    print(1)\n", "python"),
        ("- run: |\n    print(1)\n  shell: python\n", "python"),
        ("- name: S\n  run: |\n    x\n  shell: sh\n", "sh"),
        ("- run: |\n    shell: python\n", "bash"),
        ("- shell: python\n  run: |\n    x\n- run: |\n    y\n", "python"),
    ]
    for text, shell in rows:
        assert read_runs(workflow(text))[0].shell == shell
    second = read_runs(workflow(rows[-1][0]))[1]
    assert second.shell == "bash"


@pytest.mark.parametrize(
    ("text", "script"),
    [
        pytest.param("echo X\n\n\n", "echo X\n", id="trailing breaks"),
        pytest.param("echo x  \n", "echo x  \n", id="trailing spaces stay"),
        pytest.param("echo x", "echo x\n", id="no break"),
    ],
)
def test_a_script_ends_in_one_line_break(text: str, script: str) -> None:
    """Line breaks after the text are layout; nothing else is taken."""
    assert run_values.script(text) == script


def test_a_value_not_from_its_file_is_named_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The parser's refusal names the file once, whoever wrote it first."""
    path = tmp_path / "w.yml"
    path.write_text("on: push\n")

    def refused(_path: object) -> list[workflow_yaml.Run]:
        raise ValueError(reason)

    monkeypatch.setattr(workflow_yaml, "runs", refused)
    reason = "runs[0]: not an object"
    bare = f"^{re.escape(f'{path}: {reason}')}$"
    with pytest.raises(ValueError, match=bare):
        list(run_values.runs(path))
    reason = f"{path}: yq said no"
    with pytest.raises(ValueError, match=f"^{re.escape(reason)}$"):
        list(run_values.runs(path))


def test_an_empty_value_is_skipped_and_the_rest_read() -> None:
    """No Run for a blank value; the shell defaults to bash, lowercased."""

    def found(line: int, text: str, shell: str | None) -> workflow_yaml.Run:
        return workflow_yaml.Run(line, "", text, None, shell, "steps", alias=False)

    values = [found(1, "  ", None), found(2, "echo a", None), found(3, "x", " PY ")]
    got = [(r.line, r.shell) for r in run_values.runs_from(["a", "b", "c"], values)]
    assert got == [(2, "bash"), (3, "py")]


# Rows #2638's survivors asked for: each pins a branch a caller sees.
def test_a_folded_block_ends_at_a_line_that_is_not_its_text() -> None:
    """A line that is not the next piece of the text is not the block's."""
    lines = ["run: >", "  echo a", "  echo b"]
    assert run_values.folded_lines(lines, 1, "echo a echo c") == ["echo a"]
