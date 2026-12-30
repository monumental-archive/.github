"""Table tests for the one reader of `run:` values (#1846, #3098).

What a value's record holds: its line, style, text, source, interpreter
and step name, read from a planted workflow or action.
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded, run_values, shell_ceiling, workflow_shell, workflow_yaml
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


@pytest.mark.parametrize(
    "header",
    [
        pytest.param("&x\n        >", id="under its anchor"),
        pytest.param("!!str >", id="behind a tag"),
    ],
)
def test_a_folded_block_past_its_anchor_or_its_tag_is_weighed(
    tmp_path: Path, header: str
) -> None:
    """Neither is a way past the ceiling."""
    p = tmp_path / "action.yml"
    p.write_text(action(header, "a\nb"))
    [found] = run_values.runs(p)
    assert (found.style, shell_ceiling.weight(found.source)) == ("folded", 2)


def test_a_script_anchored_outside_every_step_is_linted(tmp_path: Path) -> None:
    """A matrix's list a job takes as its steps, and an `env` value a step runs."""
    path = tmp_path / "w.yml"
    path.write_text(
        "jobs:\n  j:\n    strategy:\n      matrix:\n        s: &s\n"
        "          - run: >\n              echo a\n              b\n"
        "            env: {A: &x echo c}\n          - run: *x\n    steps: *s\n"
    )
    assert [
        (run.line, run.text, run.source, run.alias) for run in run_values.linted(path)
    ] == [
        (6, "echo a b\n", "echo a\nb\n", False),
        (9, "echo c", "echo c\n", False),
    ]


def test_every_header_is_counted() -> None:
    """Each indicator form, and a trailing comment, reaches the ceiling."""
    for header in ["|", "|-", "|+", "|2", "|2-", "|-2", ">", ">-", ">+", ">2"]:
        style = run_values.LITERAL if header.startswith("|") else run_values.FOLDED
        for comment in ["", " # a note"]:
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


@pytest.mark.parametrize(
    ("source", "said"),
    [
        pytest.param(b"on: \xff\n", "^not UTF-8: byte 4 cannot", id="text"),
        pytest.param(b"jobs: [\n", "^Error: bad file ", id="yaml"),
    ],
)
def test_a_file_that_does_not_read_is_named_once(
    source: bytes, said: str, tmp_path: Path
) -> None:
    """The file is the subject, whichever reader refuses it, before its own words."""
    path = tmp_path / "w.yml"
    path.write_bytes(source)
    with pytest.raises(decoded.UndecodableError, match=said) as refused:
        list(run_values.runs(path))
    assert refused.value.subject == str(path)


def test_an_empty_value_is_skipped_and_the_rest_read() -> None:
    """No Run for a blank value; the shell defaults to bash, lowercased."""

    def found(line: int, text: str, shell: str | None) -> workflow_yaml.Run:
        return workflow_yaml.Run(line, "", text, None, shell, "steps", alias=False)

    values = [found(1, "  ", None), found(2, "echo a", None), found(3, "x", " PY ")]
    got = [(r.line, r.shell) for r in run_values.runs_from(["a", "b", "c"], values)]
    assert got == [(2, "bash"), (3, "py")]


# arbitre's test: `bash` or `sh`, or a command line
# starting with either; every other value, a name merely holding `sh`
# among them, is not linted (#2465).
@pytest.mark.parametrize(
    ("shell", "read"),
    [
        ("bash", True),
        ("sh", True),
        ("bash -e {0}", True),
        ("sh -e {0}", True),
        ("pwsh", False),
        ("powershell", False),
        ("zsh", False),
        ("fish", False),
        ("dash", False),
        ("python", False),
        ("cmd", False),
        ("bashful", False),
    ],
)
def test_only_bash_and_sh_are_linted(*, shell: str, read: bool) -> None:
    """The values that are shell to judge, as arbitre reads them."""
    run = run_values.Run(1, "", "x", "x\n", shell, None, alias=False)
    assert run_values.shell_family(run) is read


def test_an_alias_and_another_language_are_not_linted(tmp_path: Path) -> None:
    """`run: *x` is read at its anchor, and Python is not shell (#3488)."""
    path = tmp_path / "w.yml"
    path.write_text(
        workflow(
            "- run: &x echo a\n", "- run: *x\n", "- shell: python\n  run: print()\n"
        )
    )
    assert [run.text for run in run_values.runs(path)] == [
        "echo a",
        "echo a",
        "print()",
    ]
    [linted] = run_values.linted(path)
    assert (linted.text, linted.alias) == ("echo a", False)


@pytest.mark.parametrize(
    ("anchor", "alias", "read"),
    [
        pytest.param("python", "bash", [(9, "bash")], id="another language"),
        pytest.param("sh", "bash", [(6, "sh"), (9, "bash")], id="another shell"),
        pytest.param("bash", "bash", [(6, "bash")], id="the same shell"),
        pytest.param(None, "bash", [(6, "bash")], id="none, which is bash"),
        pytest.param("bash", None, [(6, "bash")], id="bash, which is none"),
    ],
)
def test_a_script_is_linted_once_under_each_shell_that_runs_it(
    tmp_path: Path, anchor: str | None, alias: str | None, read: list[tuple[int, str]]
) -> None:
    """At its alias where no such shell runs it above; weighed once (#3654)."""

    def step(shell: str | None, run: str) -> str:
        named = f"  shell: {shell}\n" if shell else "  id: x\n"
        return f"- run: {run}\n{named}"

    path = tmp_path / "w.yml"
    text = workflow(step(anchor, "&x |\n    echo a"), step(alias, "*x"))
    path.write_text(text)
    found = list(run_values.linted(path))
    assert [(run.line, run.shell, run.text) for run in found] == [
        (line, shell, "echo a\n") for line, shell in read
    ]
    weighed, _ = workflow_shell.measure([str(path)])
    assert [(run.line, lines) for _, run, lines in weighed] == [(6, 1)]


# Rows #2638's survivors asked for: each pins a branch a caller sees.
def test_a_folded_block_ends_at_a_line_that_is_not_its_text() -> None:
    """A line that is not the next piece of the text is not the block's."""
    lines = ["run: >", "  echo a", "  echo b"]
    assert run_values.folded_lines(lines, 1, "echo a echo c") == ["echo a"]
